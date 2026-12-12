from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Organisation(Base):
    __tablename__ = "organisations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    contact_email: Mapped[str | None] = mapped_column(String(255))

    # ----- Settings (admins change these on /app/settings) -----
    # What the organisation calls a course: course, programme, class, club or workshop
    course_term: Mapped[str] = mapped_column(String(20), default="course", server_default="course")
    # Which learner name to show by default when both a full name and a nickname exist
    learner_name_default: Mapped[str] = mapped_column(
        String(20), default="full", server_default="full"
    )
    # Self check-ins later than this many minutes after the start are marked Late
    late_after_minutes: Mapped[int] = mapped_column(default=10, server_default="10")
    # Learners are flagged as needing attention below this attendance rate, or after this many absences in a row
    attention_rate: Mapped[int] = mapped_column(default=75, server_default="75")
    attention_missed: Mapped[int] = mapped_column(default=3, server_default="3")
    # How long QR check-in stays open once started
    check_in_minutes: Mapped[int] = mapped_column(default=60, server_default="60")
    # Family area (off by default); what families can see when it's on
    family_access: Mapped[bool] = mapped_column(default=False, server_default=false())
    family_show_attendance: Mapped[bool] = mapped_column(default=True, server_default=true())
    family_show_progress: Mapped[bool] = mapped_column(default=True, server_default=true())
    family_show_certificates: Mapped[bool] = mapped_column(default=True, server_default=true())
    # When the admin who created the organisation accepted the terms, and which version
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terms_version: Mapped[str | None] = mapped_column(String(20))
    # Organisation logo, cleaned and stored as a PNG in the database (so it survives redeploys)
    logo_png: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    logo_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    users: Mapped[list["User"]] = relationship(back_populates="organisation")
    tracks: Mapped[list["Track"]] = relationship(back_populates="organisation")
    learners: Mapped[list["Learner"]] = relationship(back_populates="organisation")
    sessions: Mapped[list["LearningSession"]] = relationship(
        back_populates="organisation"
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"), index=True
    )
    email: Mapped[str] = mapped_column(String(255), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="facilitator")
    # Printed under their signature on certificates, for example "Code Club Lead"
    job_title: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    organisation: Mapped["Organisation"] = relationship(back_populates="users")


class Track(Base):
    """Shown to people as a 'Course' (or the organisation's own word for it)."""
    __tablename__ = "tracks"

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(default=True)
    # The staff member who runs this course; they can issue its certificates, as can admins
    lead_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    organisation: Mapped["Organisation"] = relationship(back_populates="tracks")
    lead: Mapped["User | None"] = relationship()
    enrolments: Mapped[list["Enrolment"]] = relationship(back_populates="track")
    milestones: Mapped[list["Milestone"]] = relationship(
        back_populates="track", order_by="Milestone.position"
    )


class Learner(Base):
    __tablename__ = "learners"

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"), index=True
    )
    first_name: Mapped[str | None] = mapped_column(String(50))
    last_name: Mapped[str | None] = mapped_column(String(50))
    nickname: Mapped[str | None] = mapped_column(String(50))
    # Which name to show when both a full name and a nickname exist: "full" or "nickname"
    name_preference: Mapped[str] = mapped_column(
        String(20), default="full", server_default="full"
    )
    # Worked out from the names above; used everywhere a learner is shown
    display_name: Mapped[str] = mapped_column(String(110))
    age_band: Mapped[str | None] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(default=True)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    organisation: Mapped["Organisation"] = relationship(back_populates="learners")
    enrolments: Mapped[list["Enrolment"]] = relationship(back_populates="learner")
    family_links: Mapped[list["FamilyLink"]] = relationship(back_populates="learner")

    @property
    def full_name(self) -> str:
        """Formal register order: 'Last, First'. First name alone if there's no last name."""
        if self.first_name and self.last_name:
            return f"{self.last_name}, {self.first_name}"
        return self.first_name or ""

    @property
    def has_name(self) -> bool:
        return bool(self.first_name or self.nickname)

    @property
    def other_name(self) -> str | None:
        """The name not being displayed, when the learner has both."""
        if self.full_name and self.nickname:
            return self.full_name if self.display_name == self.nickname else self.nickname
        return None

    def refresh_display_name(self) -> None:
        full = self.full_name
        if full and self.nickname:
            self.display_name = self.nickname if self.name_preference == "nickname" else full
        else:
            self.display_name = full or self.nickname or ""


class Enrolment(Base):
    __tablename__ = "enrolments"
    __table_args__ = (UniqueConstraint("learner_id", "track_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    learner_id: Mapped[int] = mapped_column(ForeignKey("learners.id"), index=True)
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id"), index=True)
    # active, completed, transferred or withdrawn. Enrolments are never deleted.
    status: Mapped[str] = mapped_column(String(20), default="active")
    enrolled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_note: Mapped[str | None] = mapped_column(String(500))
    ended_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    learner: Mapped["Learner"] = relationship(back_populates="enrolments")
    track: Mapped["Track"] = relationship(back_populates="enrolments")


class LearningSession(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"), index=True
    )
    track_id: Mapped[int | None] = mapped_column(ForeignKey("tracks.id"))
    title: Mapped[str] = mapped_column(String(200))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    location: Mapped[str | None] = mapped_column(String(200))
    check_in_token: Mapped[str | None] = mapped_column(String(64), unique=True)
    check_in_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # Cancelled sessions are kept, but don't count against attendance rates
    is_cancelled: Mapped[bool] = mapped_column(default=False, server_default=false())
    cancel_note: Mapped[str | None] = mapped_column(String(500))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    organisation: Mapped["Organisation"] = relationship(back_populates="sessions")
    track: Mapped["Track | None"] = relationship()
    attendances: Mapped[list["Attendance"]] = relationship(back_populates="session")


class Attendance(Base):
    __tablename__ = "attendances"
    __table_args__ = (UniqueConstraint("session_id", "learner_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id"), index=True)
    learner_id: Mapped[int] = mapped_column(ForeignKey("learners.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="present")  # present, late, authorised or absent
    method: Mapped[str] = mapped_column(String(20), default="qr")       # qr or staff
    checked_in_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    marked_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Anonymous marker for the phone used to self check in, never personal data
    device_hash: Mapped[str | None] = mapped_column(String(64))

    session: Mapped["LearningSession"] = relationship(back_populates="attendances")
    learner: Mapped["Learner"] = relationship()
    marked_by: Mapped["User | None"] = relationship()


class Milestone(Base):
    __tablename__ = "milestones"

    id: Mapped[int] = mapped_column(primary_key=True)
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(default=1)
    # Retired milestones are hidden from checklists but keep their past achievements
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    track: Mapped["Track"] = relationship(back_populates="milestones")


class MilestoneProgress(Base):
    __tablename__ = "milestone_progress"
    __table_args__ = (UniqueConstraint("learner_id", "milestone_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    learner_id: Mapped[int] = mapped_column(ForeignKey("learners.id"), index=True)
    milestone_id: Mapped[int] = mapped_column(
        ForeignKey("milestones.id"), index=True
    )
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    milestone: Mapped["Milestone"] = relationship()


class Invitation(Base):
    __tablename__ = "invitations"

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"), index=True
    )
    email: Mapped[str] = mapped_column(String(255), index=True)
    role: Mapped[str] = mapped_column(String(20), default="facilitator")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    organisation: Mapped["Organisation"] = relationship()
    invited_by: Mapped["User | None"] = relationship()


class ActivityLog(Base):
    """A permanent record of who changed what, and when."""
    __tablename__ = "activity_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"), index=True
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    learner_id: Mapped[int | None] = mapped_column(ForeignKey("learners.id"), index=True)
    # If a course is deleted, its log entries stay; this link just becomes empty
    track_id: Mapped[int | None] = mapped_column(
        ForeignKey("tracks.id", ondelete="SET NULL"), index=True
    )
    # Set when a family member did this (for example gave consent); user_id is then empty
    family_member_id: Mapped[int | None] = mapped_column(
        ForeignKey("family_members.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(50))
    summary: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    user: Mapped["User | None"] = relationship()
    family_member: Mapped["FamilyMember | None"] = relationship()


# ---------- Family area ----------
# Family members have their own accounts, separate from staff, so a family sign-in can
# never open a staff page. Each family member belongs to one organisation; the same email
# can be used at two organisations, each with its own account and consent.

class FamilyMember(Base):
    __tablename__ = "family_members"
    __table_args__ = (UniqueConstraint("organisation_id", "email"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"), index=True
    )
    email: Mapped[str] = mapped_column(String(255), index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    hashed_password: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Email me when my child achieves a milestone or completes a course
    notify_progress: Mapped[bool] = mapped_column(default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    organisation: Mapped["Organisation"] = relationship()
    links: Mapped[list["FamilyLink"]] = relationship(back_populates="family_member")


class FamilyLink(Base):
    """Connects one family member to one learner. Ended links are kept as a record."""
    __tablename__ = "family_links"
    __table_args__ = (UniqueConstraint("family_member_id", "learner_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    family_member_id: Mapped[int] = mapped_column(
        ForeignKey("family_members.id"), index=True
    )
    learner_id: Mapped[int] = mapped_column(ForeignKey("learners.id"), index=True)
    # parent, carer, guardian or other
    relationship_type: Mapped[str] = mapped_column(String(20), default="parent")
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    # Consent record: what was agreed, by whom (typed name) and when
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_name: Mapped[str | None] = mapped_column(String(200))
    consent_version: Mapped[str | None] = mapped_column(String(20))

    family_member: Mapped["FamilyMember"] = relationship(back_populates="links")
    learner: Mapped["Learner"] = relationship(back_populates="family_links")


class FamilyInvite(Base):
    """An invitation for a family member to connect to one learner. Only the token's hash is stored."""
    __tablename__ = "family_invites"

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"), index=True
    )
    learner_id: Mapped[int] = mapped_column(ForeignKey("learners.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    relationship_type: Mapped[str] = mapped_column(String(20), default="parent")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    learner: Mapped["Learner"] = relationship()
    invited_by: Mapped["User | None"] = relationship()


# ---------- Certificates ----------

class Certificate(Base):
    """Issued when a learner completes a course. The printed details are copied in at issue time,
    so a certificate never changes if a name or course is edited later."""
    __tablename__ = "certificates"
    __table_args__ = (
        # Only one valid (not revoked) certificate per enrolment
        Index(
            "uq_certificates_valid_enrolment", "enrolment_id", unique=True,
            postgresql_where=text("revoked_at IS NULL"), sqlite_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"), index=True
    )
    learner_id: Mapped[int] = mapped_column(ForeignKey("learners.id"), index=True)
    enrolment_id: Mapped[int] = mapped_column(ForeignKey("enrolments.id"))
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id"), index=True)
    # Public verification code printed on the certificate, for example IT-7K3M-Q9XA
    code: Mapped[str] = mapped_column(String(20), unique=True)

    # As printed
    learner_name: Mapped[str] = mapped_column(String(110))
    course_name: Mapped[str] = mapped_column(String(100))
    milestone_count: Mapped[int] = mapped_column(default=0)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    signer_name: Mapped[str] = mapped_column(String(200))
    signer_title: Mapped[str | None] = mapped_column(String(100))

    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    issued_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    revoke_reason: Mapped[str | None] = mapped_column(String(500))

    organisation: Mapped["Organisation"] = relationship()
    learner: Mapped["Learner"] = relationship()
    enrolment: Mapped["Enrolment"] = relationship()
    track: Mapped["Track"] = relationship()
    issued_by: Mapped["User | None"] = relationship(foreign_keys=[issued_by_id])

    @property
    def is_valid(self) -> bool:
        return self.revoked_at is None
