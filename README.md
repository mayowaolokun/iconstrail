# IconsTrail

![Status](https://img.shields.io/badge/status-in%20development-orange)
![License](https://img.shields.io/badge/license-MIT-blue)
![Python](https://img.shields.io/badge/python-3.12-blue)
![FastAPI](https://img.shields.io/badge/built%20with-FastAPI-009688)

**Every learner is an icon. Track their journey, prove your impact.**

IconsTrail is an open source platform that helps community learning groups run their programmes, track learner progress and show funders the difference they make.

Code clubs, coding dojos, meetups, bootcamps, library programmes and volunteer academies change lives every week, but most still track attendance on paper and build funder reports by hand. IconsTrail gives them one simple place to manage learners, record progress and prove their impact.

---

## Table of contents

- [Why IconsTrail exists](#why-iconstrail-exists)
- [Who it is for](#who-it-is-for)
- [What you gain](#what-you-gain)
- [How it works](#how-it-works)
- [Modules](#modules)
- [Roadmap](#roadmap)
- [Privacy and safeguarding](#privacy-and-safeguarding)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Contributing](#contributing)
- [License](#license)

---

## Why IconsTrail exists

Community learning groups are asked the same questions again and again by funders, libraries and partners:

- How many people do you reach?
- Do they keep coming back?
- What are they learning?
- What difference does it make?

Answering these usually means spreadsheets, paper registers and hours of manual work. Many groups simply cannot show the impact they are having, which makes funding harder to win and keep.

IconsTrail makes that evidence automatic, so organisers can spend their time teaching rather than counting.

## Who it is for

| Organisation type | Example |
| --- | --- |
| Children's coding clubs | Code Clubs, CoderDojos, library coding sessions |
| Adult learning programmes | Bootcamps, career changer academies, digital skills courses |
| Community meetups | Tech meetups, study groups, learning circles |
| Charities and volunteer groups | Youth programmes, community colleges, outreach projects |

If you run regular learning sessions and need to know who attends, how they progress and what impact you have, IconsTrail is for you.

## What you gain

### For organisers and programme leads

- **See your impact at a glance:** active learners, month on month growth, repeat attendance and progress, all calculated for you.
- **Funder reports in one click:** a clean, anonymised report ready to send to funders and partners.
- **Choose only what you need:** switch features on or off, from simple attendance to full courses.

### For facilitators and volunteers

- **Fast check-in:** learners scan a QR code at the start of a session. No paper registers.
- **Track progress simply:** tick off milestones as learners achieve them.
- **Less admin:** spend more time teaching and less time on paperwork.

### For learners

- **See your own trail** of progress through each learning track.
- **Earn recognition** when you complete a track.
- **No account needed** for younger learners. Facilitators manage everything safely.

### For funders and partners

- **Clear, trustworthy figures** drawn from real attendance and progress data.
- **Read-only access** to shared reports, with no personal learner details.

## How it works

1. **Sign up** your organisation and pick a starting template, such as *Code Club*, *Adult bootcamp* or *Meetup*.
2. **Set up your tracks**, for example *Scratch*, *Python* or *Web development*, with milestones for each.
3. **Run your sessions** and let learners check in with a QR code.
4. **Record progress** as learners reach milestones.
5. **Watch your dashboard** grow and share an impact report whenever you need one.

Every organisation's data is fully separated. Groups share the platform but never see each other's information.

## Modules

IconsTrail is modular. Every organisation gets the core, then switches on the modules it needs.

| Module | What it does | Status |
| --- | --- | --- |
| **Core** | Organisations, people, sessions, learning tracks, impact dashboard | 🛠️ In progress |
| **Attendance** | QR check-in, registers, repeat attendance tracking | 📋 Planned |
| **Progress tracking** | Milestones per track and learner progress | 📋 Planned |
| **Impact reports** | One-click anonymised reports for funders | 📋 Planned |
| **Onboarding** | Custom sign-up forms, consent capture, track choice | 📋 Planned |
| **Feedback** | Quick session ratings and comments | 📋 Planned |
| **Forms and responses** | Build surveys and collect responses | 📋 Planned |
| **Quizzes and tests** | Auto-scored quizzes to measure learning | 📋 Planned |
| **Learning content** | Lessons and linked resources for each track | 📋 Planned |
| **Assignments** | Submit work and receive marks and feedback | 📋 Planned |
| **File sharing** | Shared resource library per track | 📋 Planned |
| **Certificates** | Automatic certificates on track completion | 📋 Planned |
| **Announcements** | Messages to a track or the whole group | 📋 Planned |
| **Volunteer management** | Volunteer hours and DBS check reminders | 📋 Planned |
| **Events and booking** | Event pages, capacity and waiting lists | 📋 Planned |
| **Integrations** | CSV export, Google Sheets sync, webhooks | 📋 Planned |

## Roadmap

Development happens in phases. Each phase begins once real organisations are using the one before it, so every feature is shaped by genuine needs.

### Phase 1: Core
- [x] Project setup and architecture
- [ ] Organisation sign-up and user roles
- [x] Multi-organisation data separation
- [x] Learning tracks, learners and sessions
- [ ] QR check-in and attendance
- [ ] Progress milestones
- [ ] Impact dashboard
- [ ] Funder report export
- [ ] First live pilot with a community code club

### Phase 2: Engagement
- [ ] Onboarding forms
- [ ] Session feedback
- [ ] Custom forms and surveys
- [ ] Quizzes and tests

### Phase 3: Learning
- [ ] Learning content and resources
- [ ] Assignments and assessment
- [ ] File sharing
- [ ] Certificates
- [ ] Announcements

### Phase 4: Scale
- [ ] Volunteer management
- [ ] Events and booking
- [ ] Integrations and data export

## Privacy and safeguarding

Many learners on community programmes are children, so privacy is built in from the start.

- **Minimal data:** younger learners are recorded by display name and age band only. No email addresses, photos or dates of birth.
- **Organisations own their data:** each organisation controls, exports and can delete its own records.
- **Anonymised reporting:** funder reports never show individual learners.
- **Secure by design:** encrypted connections, hashed passwords and strict access controls on every request.
- **UK GDPR aware:** organisations act as data controllers, and IconsTrail acts as data processor.

## Tech stack

| Layer | Technology |
| --- | --- |
| Backend | [FastAPI](https://fastapi.tiangolo.com/) (Python 3.12) |
| Database | PostgreSQL with SQLAlchemy and Alembic |
| Frontend | Jinja templates, HTMX and Tailwind CSS |
| Reports | Chart.js and WeasyPrint |
| Hosting | Render |
| CI | GitHub Actions |

## Getting started

> Setup instructions will be added once the first working version is released.

To follow progress, **star** and **watch** this repository.

## Contributing

Contributions, ideas and feedback are very welcome, especially from people who run community learning programmes.

- Found a bug or have an idea? [Open an issue](../../issues).
- Want to contribute code? Contribution guidelines are coming soon.

## License

IconsTrail is licensed under the [MIT License](LICENSE).

## Author

Built by **Mayowa Samuel Olokun** of Iconslink Technologies, a Machine Learning and AI Engineer and founder of a community code club in South Yorkshire, UK.