"""PostgreSQL schema verification for Milestone 1B.

These tests run additive migrations only against the explicitly named,
loopback-only PHASE1B_TEST_DATABASE_URL configured by conftest.py.
"""

import uuid
import ipaddress

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
import pytest


@pytest.fixture
async def schema_connection(phase1b_migrated_test_database: str):
    engine = create_async_engine(
        phase1b_migrated_test_database,
        echo=False,
        pool_pre_ping=False,
        connect_args={"timeout": 5, "command_timeout": 10},
    )
    try:
        async with engine.connect() as conn:
            # Recheck the target on each connection before any test DML.
            actual = (await conn.execute(text("SELECT current_database()"))).scalar_one()
            assert actual == "perishable_yield_os_test", "refusing schema test on unexpected database"
            server_address = (await conn.execute(text("SELECT inet_server_addr()::text"))).scalar_one_or_none()
            assert server_address is not None and ipaddress.ip_address(server_address).is_loopback
            yield conn
            await conn.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_migration_revision_tables_columns_and_postgis(schema_connection):
    revision = (await schema_connection.execute(
        text("SELECT version_num FROM alembic_version")
    )).scalar_one()
    assert revision == "1c34a11c0001"

    tables = set((await schema_connection.execute(text(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
    ))).scalars())
    assert {
        "user_email_aliases",
        "auth_email_otp_challenges",
        "auth_email_outbox",
        "auth_email_otp_active_email_claims",
        "auth_rate_limit_events",
    } <= tables

    columns = set((await schema_connection.execute(text(
        "SELECT table_name || '.' || column_name FROM information_schema.columns "
        "WHERE table_schema = 'public'"
    ))).scalars())
    assert "users.email_hmac_key_id" in columns
    assert "consumers.user_id" in columns
    assert "auth_email_otp_challenges.expired_at" in columns
    assert "auth_email_otp_challenges.delivery_failed_at" in columns
    assert "auth_email_outbox.payload_ciphertext" in columns
    assert "auth_email_outbox.payload_key_id" in columns

    has_postgis = (await schema_connection.execute(text(
        "SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'postgis')"
    ))).scalar_one()
    assert has_postgis


@pytest.mark.asyncio
async def test_foreign_keys_constraints_and_required_indexes(schema_connection):
    constraints = set((await schema_connection.execute(text(
        "SELECT conname FROM pg_constraint WHERE connamespace = 'public'::regnamespace"
    ))).scalars())
    assert {
        "fk_consumers_user_id_users",
        "fk_user_email_aliases_user_id_users",
        "fk_auth_email_outbox_challenge_id_auth_email_otp_challenges",
        "fk_otp_claim_challenge",
        "ck_auth_email_otp_challenges_valid_state",
        "ck_auth_email_otp_challenges_valid_failed_attempts",
        "ck_auth_email_otp_challenges_valid_expiry",
        "ck_auth_email_otp_challenges_consumed_timestamp_matches_state",
        "ck_auth_email_otp_challenges_superseded_timestamp_matches_state",
        "ck_auth_email_otp_challenges_expired_timestamp_matches_state",
        "ck_otp_ch_delivery_failed_at",
        "ck_auth_email_otp_challenges_activation_timestamp_matches_state",
        "ck_auth_email_outbox_valid_state",
        "ck_auth_email_outbox_nonnegative_attempt_count",
        "ck_auth_email_outbox_nonnegative_lease_generation",
        "ck_auth_email_outbox_lease_fields_match",
        "ck_auth_email_outbox_lease_matches_state",
        "ck_auth_email_outbox_payload_matches_state",
        "ck_auth_email_outbox_terminal_timestamp_matches_state",
        "ck_auth_email_outbox_positive_payload_format_version",
        "uq_auth_rate_limit_event_group_scope_key",
        "ck_auth_rate_limit_events_valid_scope",
    } <= constraints

    scope_check = (await schema_connection.execute(text(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'auth_rate_limit_events'::regclass "
        "AND conname = 'ck_auth_rate_limit_events_valid_scope'"
    ))).scalar_one()
    normalized_scope_check = scope_check.lower().replace(' ', '')
    assert "scope" in normalized_scope_check
    assert all(
        value in normalized_scope_check
        for value in ("email_request", "ip_request", "ip_verify")
    )
    assert "any(" in normalized_scope_check or "in(" in normalized_scope_check

    indexes = set((await schema_connection.execute(text(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    ))).scalars())
    assert {
        "uq_consumers_user_id",
        "ix_user_email_aliases_user_id",
        "ix_auth_email_otp_challenges_email_created",
        "ix_auth_email_otp_challenges_expires_at",
        "ix_auth_email_outbox_state_next_attempt",
        "ix_auth_email_outbox_state_lease_expiry",
        "ix_auth_email_outbox_terminal_at",
        "ix_auth_email_otp_active_email_claims_challenge_id",
        "ix_auth_rate_limit_events_scope_identifier_time",
        "ix_auth_rate_limit_events_occurred_at",
    } <= indexes


@pytest.mark.asyncio
async def test_challenge_timestamp_and_attempt_constraints(schema_connection):
    bad_id = uuid.uuid4()
    with pytest.raises(IntegrityError):
        async with schema_connection.begin_nested():
            await schema_connection.execute(text(
                "INSERT INTO auth_email_otp_challenges "
                "(id,email_hmac_key_id,email_hmac,code_digest_key_id,code_digest,state,failed_attempts,created_at,expires_at) "
                "VALUES (:id,'test-v1',:email,'test-v1',:digest,'pending_delivery',6,now(),now()+interval '5 minutes')"
            ), {"id": bad_id, "email": uuid.uuid4().hex * 2, "digest": uuid.uuid4().hex * 2})

    with pytest.raises(IntegrityError):
        async with schema_connection.begin_nested():
            await schema_connection.execute(text(
                "INSERT INTO auth_email_otp_challenges "
                "(id,email_hmac_key_id,email_hmac,code_digest_key_id,code_digest,state,created_at,expires_at) "
                "VALUES (:id,'test-v1',:email,'test-v1',:digest,'expired',now(),now()+interval '5 minutes')"
            ), {"id": uuid.uuid4(), "email": uuid.uuid4().hex * 2, "digest": uuid.uuid4().hex * 2})

    with pytest.raises(IntegrityError):
        async with schema_connection.begin_nested():
            await schema_connection.execute(text(
                "INSERT INTO auth_email_otp_challenges "
                "(id,email_hmac_key_id,email_hmac,code_digest_key_id,code_digest,state,created_at,expires_at) "
                "VALUES (:id,'test-v1',:email,'test-v1',:digest,'delivery_failed',now(),now()+interval '5 minutes')"
            ), {"id": uuid.uuid4(), "email": uuid.uuid4().hex * 2, "digest": uuid.uuid4().hex * 2})


@pytest.mark.asyncio
async def test_outbox_expired_terminal_rules_and_payload_clearing(schema_connection):
    challenge_id = uuid.uuid4()
    await schema_connection.execute(text(
        "INSERT INTO auth_email_otp_challenges "
        "(id,email_hmac_key_id,email_hmac,code_digest_key_id,code_digest,state,created_at,expires_at) "
        "VALUES (:id,'test-v1',:email,'test-v1',:digest,'pending_delivery',now(),now()+interval '5 minutes')"
    ), {"id": challenge_id, "email": uuid.uuid4().hex * 2, "digest": uuid.uuid4().hex * 2})

    with pytest.raises(IntegrityError):
        async with schema_connection.begin_nested():
            await schema_connection.execute(text(
                "INSERT INTO auth_email_outbox "
                "(challenge_id,state,provider_idempotency_key,terminal_at) "
                "VALUES (:challenge,'expired',:idem,NULL)"
            ), {"challenge": challenge_id, "idem": uuid.uuid4()})

    with pytest.raises(IntegrityError):
        async with schema_connection.begin_nested():
            await schema_connection.execute(text(
                "INSERT INTO auth_email_outbox "
                "(challenge_id,state,provider_idempotency_key,terminal_at,lease_owner,lease_expires_at) "
                "VALUES (:challenge,'expired',:idem,now(),:owner,now()+interval '1 minute')"
            ), {"challenge": challenge_id, "idem": uuid.uuid4(), "owner": uuid.uuid4()})

    await schema_connection.execute(text(
        "INSERT INTO auth_email_outbox "
        "(challenge_id,state,provider_idempotency_key,terminal_at) "
        "VALUES (:challenge,'expired',:idem,now())"
    ), {"challenge": challenge_id, "idem": uuid.uuid4()})


@pytest.mark.asyncio
async def test_alias_unique_conflict_and_cross_version_conflict_detection(schema_connection):
    first_user, second_user = uuid.uuid4(), uuid.uuid4()
    await schema_connection.execute(text(
        "INSERT INTO users (id,email_hmac,email_hmac_key_id,is_active,is_ops_admin) "
        "VALUES (:id,:email,'key-a',true,false),(:id2,:email2,'key-b',true,false)"
    ), {
        "id": first_user,
        "id2": second_user,
        "email": uuid.uuid4().hex * 2,
        "email2": uuid.uuid4().hex * 2,
    })
    alias_a, alias_b = uuid.uuid4().hex * 2, uuid.uuid4().hex * 2
    await schema_connection.execute(text(
        "INSERT INTO user_email_aliases (key_id,email_hmac,user_id) "
        "VALUES ('key-a',:alias_a,:user_a),('key-b',:alias_b,:user_b)"
    ), {"alias_a": alias_a, "alias_b": alias_b, "user_a": first_user, "user_b": second_user})

    resolved_ids = set((await schema_connection.execute(text(
        "SELECT DISTINCT user_id FROM user_email_aliases "
        "WHERE (key_id='key-a' AND email_hmac=:alias_a) "
        "OR (key_id='key-b' AND email_hmac=:alias_b)"
    ), {"alias_a": alias_a, "alias_b": alias_b})).scalars())
    # Application lookup must fail closed when versions resolve to different users.
    assert resolved_ids == {first_user, second_user}

    with pytest.raises(IntegrityError):
        async with schema_connection.begin_nested():
            await schema_connection.execute(text(
                "INSERT INTO user_email_aliases (key_id,email_hmac,user_id) "
                "VALUES ('key-a',:alias,:user)"
            ), {"alias": alias_a, "user": second_user})


@pytest.mark.asyncio
async def test_consumer_user_link_is_nullable_unique_and_set_null_on_delete(schema_connection):
    user_id = uuid.uuid4()
    await schema_connection.execute(text(
        "INSERT INTO users (id,email_hmac,email_hmac_key_id,is_active,is_ops_admin) "
        "VALUES (:id,:email,'test-v1',true,false)"
    ), {"id": user_id, "email": uuid.uuid4().hex * 2})
    consumer_id = uuid.uuid4()
    await schema_connection.execute(text(
        "INSERT INTO consumers "
        "(id,user_id,pseudo_id,phone_hmac,trust_score,no_show_count,status) "
        "VALUES (:id,:user_id,:pseudo,:phone,1.0,0,'active')"
    ), {
        "id": consumer_id,
        "user_id": user_id,
        "pseudo": uuid.uuid4().hex,
        "phone": uuid.uuid4().hex * 2,
    })

    with pytest.raises(IntegrityError):
        async with schema_connection.begin_nested():
            await schema_connection.execute(text(
                "INSERT INTO consumers "
                "(id,user_id,pseudo_id,phone_hmac,trust_score,no_show_count,status) "
                "VALUES (:id,:user_id,:pseudo,:phone,1.0,0,'active')"
            ), {
                "id": uuid.uuid4(),
                "user_id": user_id,
                "pseudo": uuid.uuid4().hex,
                "phone": uuid.uuid4().hex * 2,
            })

    await schema_connection.execute(text("DELETE FROM users WHERE id=:id"), {"id": user_id})
    linked_user = (await schema_connection.execute(text(
        "SELECT user_id FROM consumers WHERE id=:id"
    ), {"id": consumer_id})).scalar_one()
    assert linked_user is None


@pytest.mark.asyncio
async def test_active_email_claim_unique_across_hmac_aliases(schema_connection):
    first_challenge, second_challenge = uuid.uuid4(), uuid.uuid4()
    for challenge_id in (first_challenge, second_challenge):
        await schema_connection.execute(text(
            "INSERT INTO auth_email_otp_challenges "
            "(id,email_hmac_key_id,email_hmac,code_digest_key_id,code_digest,state,created_at,expires_at,activated_at) "
            "VALUES (:id,'key-a',:email,'digest-v1',:digest,'active',now(),now()+interval '5 minutes',now())"
        ), {
            "id": challenge_id,
            "email": uuid.uuid4().hex * 2,
            "digest": uuid.uuid4().hex * 2,
        })

    shared_alias = uuid.uuid4().hex * 2
    await schema_connection.execute(text(
        "INSERT INTO auth_email_otp_active_email_claims (key_id,email_hmac,challenge_id) "
        "VALUES ('key-a',:alias,:challenge)"
    ), {"alias": shared_alias, "challenge": first_challenge})
    with pytest.raises(IntegrityError):
        async with schema_connection.begin_nested():
            await schema_connection.execute(text(
                "INSERT INTO auth_email_otp_active_email_claims (key_id,email_hmac,challenge_id) "
                "VALUES ('key-a',:alias,:challenge)"
            ), {"alias": shared_alias, "challenge": second_challenge})


@pytest.mark.asyncio
async def test_rate_limit_event_groups_allow_one_alias_per_version(schema_connection):
    event_group = uuid.uuid4()
    await schema_connection.execute(text(
        "INSERT INTO auth_rate_limit_events "
        "(event_group_id,scope,identifier_key_id,identifier_hmac) "
        "VALUES (:group_id,'ip_request','key-a',:hash_a),(:group_id,'ip_request','key-b',:hash_b)"
    ), {
        "group_id": event_group,
        "hash_a": uuid.uuid4().hex * 2,
        "hash_b": uuid.uuid4().hex * 2,
    })
    with pytest.raises(IntegrityError):
        async with schema_connection.begin_nested():
            await schema_connection.execute(text(
                "INSERT INTO auth_rate_limit_events "
                "(event_group_id,scope,identifier_key_id,identifier_hmac) "
                "VALUES (:group_id,'ip_request','key-a',:hash)"
            ), {"group_id": event_group, "hash": uuid.uuid4().hex * 2})
