# Production owner and job identity

The Worker generates canonical ULIDs at the reservation boundary. It authenticates
the Dispatch role before associating each reservation with its internal owner. The
source commit, Plan slug, document slugs, package digest and bound client origin
remain part of the existing NDJSON contract. The selected plan's ID is pinned
from the retained production catalogue and sent in the authenticated server notice.

AUTOSCRIBE_EDITORIAL_PRINCIPALS is a secret containing the owner-scoped
Dispatch, Retrieve and maintenance grants. Bearer hashes are checked without
loading credential material from request fields. Existing server-specific
pipeline credentials are read from AUTOSCRIBE_PRINCIPALS and remain restricted
to their assigned server. The existing production notification destination
and ingress secret are reused. No job has mandatory project metadata.

Migration 0005 rejects any nonempty legacy job table. Quiesce all ingress,
verify both job stores and R2, and retain a D1 recovery bookmark before applying.
Deploy compatible clients, Biznet and Worker before reopening the edge. Inspect
abandoned reservations and resolve them through existing owner-scoped maintenance
routes. No automatic recovery service is introduced.
