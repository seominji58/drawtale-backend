"""use mode, child number · icon, guardian consents (보호자 · 선생님 계정 다시 설계)

2026-11-18 설계 「보호자-교사-계정」 다시 설계한 판 (원칙 네 개, 승인 대기 없음).
- users.use_mode: 가입 직후 「어떻게 쓰실 건가요?」 (home · school · both)
- child_profiles.number: 아이 번호 (보호자가 선생님께 알려 주면 선생님이 붙는다), icon: 아이가 고른 표시
- guardian_consents: 동의를 어떻게 확인했는지 (guardian_self · school_written)
- 있던 아이에게 번호를 붙이고, 보호자 연결이 있는 아이는 guardian_self 동의 기록을 만든다

Revision ID: a8b9c0d1e2f4
Revises: f7a8b9c0d1e2
Create Date: 2026-11-18 12:00:00.000000

"""

import secrets
import uuid
from datetime import UTC, datetime
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a8b9c0d1e2f4"
down_revision: Union[str, Sequence[str], None] = "f7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def upgrade() -> None:
    op.add_column("users", sa.Column("use_mode", sa.String(length=10), nullable=True))
    with op.batch_alter_table("child_profiles") as batch:
        batch.add_column(sa.Column("number", sa.String(length=12), nullable=True))
        batch.add_column(sa.Column("icon", sa.String(length=20), nullable=True))
        batch.create_unique_constraint("uq_child_profiles_number", ["number"])
    op.create_table(
        "guardian_consents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("child_profile_id", sa.Uuid(), nullable=False),
        sa.Column("method", sa.String(length=20), nullable=False),
        sa.Column("confirmed_by", sa.Uuid(), nullable=True),
        sa.Column("school_selected", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["child_profile_id"], ["child_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["confirmed_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_guardian_consents_child_profile_id"), "guardian_consents", ["child_profile_id"], unique=False)

    conn = op.get_bind()
    profiles = sa.table("child_profiles", sa.column("id", sa.Uuid()), sa.column("number", sa.String()))
    members = sa.table("child_members", sa.column("child_profile_id", sa.Uuid()), sa.column("user_id", sa.Uuid()),
                       sa.column("relation", sa.String()), sa.column("status", sa.String()))
    consents = sa.table(
        "guardian_consents", sa.column("id", sa.Uuid()), sa.column("child_profile_id", sa.Uuid()),
        sa.column("method", sa.String()), sa.column("confirmed_by", sa.Uuid()), sa.column("school_selected", sa.Boolean()),
        sa.column("created_at", sa.DateTime(timezone=True)), sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    used: set[str] = set()
    now = datetime.now(UTC)
    for (cid,) in conn.execute(sa.select(profiles.c.id)).all():
        code = "".join(secrets.choice(_CHARS) for _ in range(8))
        while code in used:
            code = "".join(secrets.choice(_CHARS) for _ in range(8))
        used.add(code)
        conn.execute(profiles.update().where(profiles.c.id == cid).values(number=code))
    for cid, uid in conn.execute(
        sa.select(members.c.child_profile_id, members.c.user_id)
        .where(members.c.relation == "guardian", members.c.status == "active")
    ).all():
        conn.execute(consents.insert().values(id=uuid.uuid4(), child_profile_id=cid, method="guardian_self",
                                              confirmed_by=uid, school_selected=False, created_at=now, updated_at=now))


def downgrade() -> None:
    op.drop_index(op.f("ix_guardian_consents_child_profile_id"), table_name="guardian_consents")
    op.drop_table("guardian_consents")
    with op.batch_alter_table("child_profiles") as batch:
        batch.drop_constraint("uq_child_profiles_number", type_="unique")
        batch.drop_column("icon")
        batch.drop_column("number")
    op.drop_column("users", "use_mode")
