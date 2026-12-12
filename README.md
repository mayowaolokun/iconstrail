# IconsTrail

![Status](https://img.shields.io/badge/status-live%20%C2%B7%20in%20active%20development-12854F)
![License](https://img.shields.io/badge/license-MIT-blue)
![Python](https://img.shields.io/badge/python-3.12-blue)
![FastAPI](https://img.shields.io/badge/built%20with-FastAPI-009688)
![PostgreSQL](https://img.shields.io/badge/database-PostgreSQL-336791)
![Accessibility](https://img.shields.io/badge/accessibility-WCAG%202.2%20AA-12854F)

**Every learner is an icon. Every session builds their trail.**

IconsTrail is a free, open source platform that helps community learning groups run their programmes, track learner progress and show funders the difference they make.

Code clubs, libraries, schools, colleges, bootcamps and volunteer academies change lives every week, for children and adults alike. Most still track attendance on paper and build funder reports by hand. IconsTrail gives them one simple, secure place to take registers, follow progress, award certificates anyone can verify, and prove their impact.

**Use it free at [iconstrail.org](https://iconstrail.org)**, or run your own copy from this repository.

---

## Table of contents

- [Why IconsTrail exists](#why-iconstrail-exists)
- [Who it is for](#who-it-is-for)
- [What you gain](#what-you-gain)
- [How it works](#how-it-works)
- [Modules](#modules)
- [Roadmap](#roadmap)
- [Privacy, safeguarding and accessibility](#privacy-safeguarding-and-accessibility)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Deploying to Render](#deploying-to-render)
- [Contributing](#contributing)
- [License](#license)

---

## Why IconsTrail exists

Community learning groups are asked the same questions again and again by funders, libraries and partners:

- How many people do you reach?
- Do they keep coming back?
- What are they learning?
- What difference does it make?

Answering these usually means spreadsheets, paper registers and hours of manual work. Many groups simply cannot show the impact they are having, which makes funding harder to win and keep. Commercial tools are often built for large schools or businesses, cost money, and hold more personal data than a volunteer-run group needs.

IconsTrail makes that evidence automatic and keeps learner data to a minimum, so organisers can spend their time teaching rather than counting. Because it is free and open source, any group, anywhere, can use it.

## Who it is for

| Organisation type | Example |
| --- | --- |
| Children's coding clubs | Code Clubs, CoderDojos, library coding sessions |
| Schools and colleges | After-school clubs, computing classes, enrichment programmes |
| Adult learning programmes | Digital skills courses, ESOL, evening classes, career changer bootcamps |
| Libraries and community centres | Regular learning sessions, workshops and programmes |
| Charities and volunteer groups | Youth programmes, outreach projects, learning circles |

If you run regular learning sessions and need to know who attends, how they progress and what impact you have, IconsTrail is for you. Each organisation chooses its own wording: course, class, club, programme or workshop.

## What you gain

### For organisers and programme leads

- **See your impact at a glance:**
  - active learners, check-ins and attendance rate;
  - new and returning learners, milestones, completions and certificates;
  - every figure compared with the previous period.
- **Compare classes and age bands** side by side, with multi-select filters throughout.
- **Funder reports in one click:** a branded PDF with clear definitions, where small groups are protected.
- **Know who needs a call:** learners below your chosen attendance rate, or absent several sessions in a row, are listed automatically.

### For staff and volunteers

- **Fast registers:** tap to mark present, late, absent or authorised absence, on any phone, tablet or computer.
- **QR self check-in** for learners with phones, with late arrivals marked automatically.
- **Track progress simply:** tick off milestones as learners achieve them.
- **Print or download** attendance registers (PDF and CSV) and sign-in sheets for any session.

### For learners

- **A clear trail** of progress through each class, milestone by milestone.
- **Certificates** with a unique code and QR code that anyone can verify online.
- **No account needed** for younger learners. Staff manage everything safely.

### For families

- **An optional, consent-based family area** with its own secure sign-in.
- **Upcoming sessions**, with one-tap "add to calendar".
- **Attendance, progress and certificates**, as the organisation allows.
- **Email updates** about milestones and any cancelled session.

### For funders and partners

- **Clear, trustworthy figures** drawn from real registers and progress records.
- **Anonymised reports** with no personal learner details.
- **Public certificate checks** at [iconstrail.org/verify](https://iconstrail.org/verify).

## How it works

```mermaid
flowchart LR
    A["1. Create your organisation<br/>Free sign-up, invite your team"] --> B["2. Add classes and learners<br/>Milestones for each class"]
    B --> C["3. Run sessions<br/>Tap the register or QR check-in"]
    C --> D["4. Track progress<br/>Milestones and attendance"]
    D --> E["5. Celebrate and share<br/>Certificates, funder reports,<br/>family updates"]
    E -. every new session .-> C
```

1. **Create your organisation** for free and invite your staff and volunteers, each with the right role.
2. **Add your classes**, for example *Scratch*, *Python* or *Digital skills*, with milestones for each, then enrol your learners.
3. **Run your sessions.** Mark the register in seconds, or let learners check in with a QR code.
4. **Track progress** as learners reach milestones, and watch attendance build up session by session.
5. **Celebrate and share:** issue verifiable certificates, download funder reports and keep families informed.

Every organisation's data is kept separate. Groups share the platform but never see each other's information.

## Modules

IconsTrail is modular. Every organisation gets the core, then uses the parts it needs.

| Module | What it does | Status |
| --- | --- | --- |
| **Core** | Organisations, roles, team invitations, classes, learners, enrolments, sessions, activity log | ✅ Live |
| **Attendance** | Registers, QR check-in, authorised absence, Attendance page, needs attention, weekly trends | ✅ Live |
| **Progress tracking** | Milestones per class, learner progress, enrolment outcomes | ✅ Live |
| **Impact dashboard** | Live figures, monthly trends, age bands, class comparison, previous period changes | ✅ Live |
| **Reports and exports** | PDF funder report, PDF attendance register, CSV export, printable sign-in sheets | ✅ Live |
| **Certificates** | Branded certificates with signature, code and QR, public verification, revoke and reissue | ✅ Live |
| **Family area** | Consent-based parent and carer accounts, upcoming sessions, progress, certificates, email updates | ✅ Live |
| **Learner record** | One complete view of attendance, progress and certificates for staff and families | 🛠️ In progress |
| **Reminders** | Emails the day before a session | 📋 Planned |
| **Onboarding** | Custom sign-up forms, consent capture, class choice | 📋 Planned |
| **Feedback** | Quick session ratings and comments | 📋 Planned |
| **Quizzes and tests** | Simple scored quizzes to measure learning | 📋 Planned |
| **Learning content** | Lessons and linked resources for each class | 📋 Planned |
| **Announcements** | Messages to a class or the whole group | 📋 Planned |
| **Volunteer management** | Volunteer hours and DBS check reminders | 📋 Planned |
| **Events and booking** | Event pages, capacity and waiting lists | 📋 Planned |
| **Integrations** | Google Sheets sync and webhooks | 📋 Planned |

## Roadmap

Development happens in phases. Each phase is shaped by the organisations using the one before it.

### Phase 1: Core ✅
- [x] Project setup and architecture
- [x] Organisation sign-up, user roles and team invitations
- [x] Data kept separate for each organisation
- [x] Classes, learners, enrolments and sessions
- [x] Registers, QR check-in and authorised absence
- [x] Progress milestones
- [x] Impact dashboard
- [x] Funder report export
- [x] Verifiable certificates
- [x] Family area
- [x] Attendance page with PDF and CSV downloads
- [x] Privacy notice, terms with data processing terms, accessibility statement
- [x] Live service at [iconstrail.org](https://iconstrail.org)

### Phase 2: Pilot and polish 🛠️
- [ ] First live pilots with community learning groups
- [ ] Complete learner record for staff and families
- [ ] Session reminder emails
- [ ] Organisation data export and deletion

### Phase 3: Engagement
- [ ] Onboarding forms
- [ ] Session feedback
- [ ] Custom forms and surveys
- [ ] Quizzes and tests

### Phase 4: Learning and scale
- [ ] Learning content and resources
- [ ] Announcements
- [ ] Volunteer management
- [ ] Events and booking
- [ ] Integrations

## Privacy, safeguarding and accessibility

Many learners on community programmes are children, so privacy is built in from the start.

- **Minimal data:** learners are recorded by name or nickname and an age band only. There are no dates of birth or photos, and children don't need email addresses.
- **Organisations own their data:** each organisation is the data controller, and IconsTrail acts as its processor under written data processing terms (UK GDPR Article 28).
- **Families by invitation and consent only**, and each family sees only their own child.
- **Anonymised reporting:** funder reports never show individual learners, and small groups are protected.
- **Secure by design:**
  - encrypted connections and Argon2 password hashing;
  - CSRF protection, a strict content security policy and other security headers;
  - organisation checks on every request, and a full activity log.
- **Hosted in the EU**, with no advertising, tracking or sale of data.
- **Accessible:** built to WCAG 2.2 AA, with full keyboard and screen reader support. It is responsive on phones, tablets and computers, and every chart has a data table.

Read the [privacy notice](https://iconstrail.org/privacy), [terms](https://iconstrail.org/terms) and [accessibility statement](https://iconstrail.org/accessibility).

## Tech stack

| Layer | Technology |
| --- | --- |
| Backend | [FastAPI](https://fastapi.tiangolo.com/) on Python 3.12 |
| Database | PostgreSQL with SQLAlchemy 2 and Alembic migrations |
| Frontend | Server-rendered Jinja templates, hand-written CSS and progressive JavaScript (core tasks work without it) |
| Charts | Chart.js, served from the app itself, with an accessible data table for every chart |
| PDFs | fpdf2 for funder reports, attendance registers, sign-in sheets and certificates |
| Security | Argon2 (pwdlib), signed sessions (itsdangerous), CSRF protection, security headers |
| Email | Brevo transactional API, or any SMTP server |
| Hosting | Render (web service and PostgreSQL, EU region), with Cloudflare for DNS and email routing |

## Getting started

You need **Python 3.12** and **PostgreSQL**.

```bash
git clone https://github.com/mayowaolokun/iconstrail.git
cd iconstrail
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS or Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Create a PostgreSQL database called `iconstrail`. Then copy `.env.example` to `.env`, and set `DATABASE_URL` and a long random `SECRET_KEY`. You can generate a key with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Create the tables and start the app:

```bash
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 and create your organisation. Without email settings, invitations and password reset emails are printed in the terminal.

> Never commit your `.env` file. It is listed in `.gitignore`.

### Configuration

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string |
| `SECRET_KEY` | Signs sessions and links; at least 32 characters in production |
| `ENVIRONMENT` | `development` or `production` |
| `BASE_URL` | Public address used in emails, for example `https://iconstrail.org` |
| `SESSION_HTTPS_ONLY` | `true` in production |
| `MAIL_API_KEY` or `SMTP_HOST` | Email delivery through Brevo, or any SMTP server |
| `MAIL_FROM` | Sender name and address |
| `CONTACT_EMAIL` | Public contact for privacy and support questions |

In production, the app refuses to start if any setting is unsafe, rather than run insecurely.

## Deploying to Render

The repository includes a `render.yaml` blueprint that creates the web service and its PostgreSQL database together, in Render's EU (Frankfurt) region.

1. In Render, choose **New**, then **Blueprint**, and select your copy of this repository.
2. Enter `MAIL_API_KEY`, `MAIL_FROM` and `CONTACT_EMAIL` when prompted. `SECRET_KEY` is generated for you.
3. If you use your own domain, add `BASE_URL` after the first deploy, then redeploy.

Each push to `main` deploys automatically. Database migrations run before the new version goes live, and if a migration fails, the previous version keeps running.

## Contributing

Contributions, ideas and feedback are very welcome, especially from people who run community learning programmes.

- **Found a bug or have an idea?** [Open an issue](https://github.com/mayowaolokun/iconstrail/issues).
- **Run a club, library programme or class and want to try it?** Email [info@iconstrail.org](mailto:info@iconstrail.org).
- **Want to contribute code?** Please open an issue first so we can agree the approach. Keep pages accessible (WCAG 2.2 AA), keep learner data to a minimum, and include a database migration for any change to the data model.

## License

IconsTrail is licensed under the [MIT License](LICENSE).

## Author

Built by **Mayowa Samuel Olokun** of Iconslink Technologies, a Machine Learning and AI Engineer and founder of a community code club in South Yorkshire, UK.
