# Hub OS: 13 modules, 10 roles

Source: the CoLab Jos Hub OS System Map whiteboard (module breakdown and screens by role). Each module owns its data
and talks to others through services. Lower layers first.

| Layer | Module | Owns | Roles that open it |
|---|---|---|---|
| 1 Foundation | 001 Identity + accounts | Person (User), RoleGrant | everyone (own profile), ops (roles) |
| 1 | 012 Admin + audit | Approval, AuditLog, HubSetting | ops, events, finance, media (their approvals) |
| 1 | 002 Membership | MembershipPlan, Membership | visitor, member, finance |
| 1 | 005 Access + occupancy | AccessSession, VisitorPass | reception, ops |
| 2 Hub operations | 006 Reception + inquiries | Inquiry | visitor (asks), reception |
| 2 | 007 Facilities + calendar | Space, Resource, Booking, ClosedDay | host, events, courses, ops |
| 2 | 011 Network ops | Device, NetworkPolicy, HealthSample | IT, ops |
| 3 Programmes and money | 003 Events + ticketing | Event, TicketType, Registration | visitor, member, host, reception, events |
| 3 | 004 Payments | Order, LedgerEntry, Refund, WebhookEvent | buyer, reception (cash), host (payout), finance |
| 3 | 008 Courses | Course, Cohort, Session, Enrolment, Material | visitor, member, courses |
| 3 | 009 Communications | Template, Campaign, Suppression, Notification | media, everyone (unsubscribe) |
| 4 Public presence | 010 Publishing | DesignTemplate, Publication | media, events |
| 4 | 013 Reports + AI | saved reports | ops (answers respect the asker's roles) |

## Rules enforced in the database
- No overlapping approved events or bookings in one space (exclusion constraint / triggers).
- Never more registrations than capacity; one registration per phone per event.
- Whoever asks can't approve (check constraint on Approval).
- Audit log and payment ledger are append-only (triggers refuse UPDATE and DELETE).
- A payment counts only after the server verifies it with Paystack; one Paystack event is processed once.
- Money is stored in kobo (integers).

## Acceptance (one test file per module, named after the module)
Each module's tests cover its "Does" list from the System Map and the access rule for every role that must not see it.
