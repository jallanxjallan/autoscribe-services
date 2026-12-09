# Model Management server source reconciliation

The three supporting server entry points below were recovered byte-for-byte from the installed Model Management release `04c12216e0d014d08a7052cd60efa491058e5ae4`. This records source snapshot recovery, not restoration of an unavailable original commit. The live backend and its Common bundle are unchanged.

The repository register, current main trees of AutoScribe Server/Client, Services, Agent, Common, Extensions and Model Management Client, the owner repository list and default-branch code search were examined. The installed revision was not available from AutoScribe Client. These supporting server scripts now belong to `autoscribe-services/scripts`; the client repository remains client-only.

- `scripts/train-submit.py`: SHA-256 `43fb1b483ea4e051da52ff682bac42b074bbecad022bb855c94da0e4c91141ac`.
- `scripts/train-candidate.py`: SHA-256 `94e27d344a4f39b6434e56bf5e8c741ecaee122e6a7bfd9c381fe3f8d9864118`.
- `scripts/dropbox_package.py`: SHA-256 `53c552304841c85bc17b0e12fa99ec41480c65c120df20ac33dafbbc949cda8c`.

Training, retrieval candidates and corpus data remain under the existing application data directory; none is incorporated into source.
