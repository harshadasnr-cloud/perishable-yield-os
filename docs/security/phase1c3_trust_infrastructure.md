# Phase 1C.3 Trust Infrastructure Foundation

## Scope and guarantees

The local foundation defines protocol primitives and interfaces only. It does
not provide a production signer, trust-bundle provider, revision database,
inventory attestor, startup integration, database write guard, or identity
creation authorization. Identity creation remains OFF.

Local tests use ephemeral synthetic Ed25519 keys and in-memory fakes. Passing
those tests proves protocol behavior in the test process only; it does not prove
provider authenticity, PostgreSQL atomicity, secure key custody, revocation
delivery, or deployment controls.

## Canonical payload and signature

Manifest payloads use the `rfc8785` implementation of RFC 8785 JCS. Invalid
types and duplicate JSON keys are rejected. No hand-written or approximate JSON
serializer is permitted. Key IDs are case-sensitive ASCII matching
`[a-z0-9][a-z0-9._-]{0,63}`. Ed25519 public keys are raw 32-byte values;
signatures are 64 bytes. Encoded values use canonical unpadded base64url.

The manifest signature input is exactly:

```text
UTF8("KhaaliNahi identity manifest v1") || 0x00
|| UTF8(signing_key_id) || 0x00
|| JCS(manifest_payload)
```

The signing key ID is therefore authenticated as part of the signed message.
Trust-bundle signatures use a separate domain separator and likewise bind the
bundle signer key ID.

## Root-authenticated trust bundle

The bundle includes protocol, trust-domain, monotonically managed bundle
revision, and a list of entries containing key ID, public key, validity interval,
and optional revocation time. The pinned root is supplied out-of-band and must
match the bundle trust domain. Reject unknown schemas, invalid timestamps,
expired or revoked roots/entries, duplicate IDs, and duplicate public-key bytes
within one trust domain. A revoked entry cannot verify new manifests after its
revocation time.

This data structure does not itself retrieve or independently authenticate the
root. Deployment must provision that trust path separately.

## Revision-floor repository contract

`RevisionFloorRepository.compare_and_advance` describes the PostgreSQL-backed
CAS contract. It receives the caller-owned `AsyncSession` and must not commit,
roll back, or begin another transaction. It must serialize by issuer/audience
and return `ADVANCED`, `UNCHANGED` (equal revision and digest), `ROLLBACK`, or
`EQUIVOCATION` (equal revision, different digest). It must never lower or delete
the floor. Only a restricted validator principal may advance it; the ordinary
application database role must not have direct floor write privileges.

No table or SQL implementation is included. A future production implementation
requires reviewed schema, a migration, atomic PostgreSQL concurrency tests, an
audited bootstrap procedure, and backup/restore protections.

## Read-only inventory audit contract

The auditor receives a caller-established consistent snapshot and returns only
aggregate counts bound to environment, database identity, schema fingerprint,
snapshot ID, and policy revision. It must not mutate data or return emails, User
IDs, digests, ciphertext, or row-level findings. A report is certifiable only
when coverage is complete and unresolved provenance, inaccessible encrypted
emails, ownership conflicts, ambiguous ownership, and audit failures are all
zero. This contract does not sign or certify the report; that requires an
independent production attestor.

## Database roles and write freeze

Provision separate generation-specific writer credentials. During inventory,
drain identity-writing requests and enforce a database-level write freeze with
privilege revocation and/or a database guard. An application feature flag alone
is insufficient. The inventory auditor is read-only. The revision validator
cannot lower floors. The break-glass administrator is separate, tightly
controlled, and audited; any break-glass identity write invalidates inventory
certification and requires a complete fresh audit. Old instance credentials
must be revoked before cutover completes.

## Production dependencies still required

- Independently controlled Ed25519 signer and signing-key rotation/revocation.
- Root-authenticated trust-bundle distribution and workload identity.
- Strongly consistent revision-floor storage with monotonic CAS and recovery.
- Complete read-only audit plus independent attestation authority.
- Database roles, write freeze, writer-generation revocation, and break-glass
  operations.
- Startup/refresh integration enforcing the 60-second maximum revocation bound.

Until these exist and are tested, these local primitives must not be treated as
production authorization. No route or identity creation gate is changed here.
