"""child profiles and members (보호자 · 교사 계정 1단계)

자료(그림 · 이야기)의 주인을 계정이 아니라 아이로 옮기는 기반 (2026-11-17, 설계 검토 「보호자-교사-계정-설계-검토」 11장).
학교 태블릿에서 교사 계정으로 만든 이야기를 보호자 계정으로 볼 수 없던 문제를 풀기 위한 첫 단계다.

- 새 표: child_profiles (아이), child_members (어른과 아이의 연결, 역할은 연결마다)
- characters 에 child_profile_id (이 그림이 누구의 것인지) · context (home | school, 다음 단계에서 씀)
- 기존 자료 옮기기: 그림을 올린 계정마다 「기본 아이」 하나를 만들고 그 계정을 보호자로 연결, 그 계정의 그림을 그 아이로.
  주인 없는 그림(예전 비회원)은 그대로 둔다
- 화면 · API 동작은 그대로 (권한 검사는 올린 계정과 연결된 어른을 둘 다 허용, app/core/authz.py)

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-11-17 12:00:00.000000

"""

import uuid
from datetime import UTC, datetime
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e6f7a8b9c0d1"
down_revision: Union[str, Sequence[str], None] = "d5e6f7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "child_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("nickname", sa.String(length=20), nullable=True),
        sa.Column("consent_status", sa.String(length=10), server_default="active", nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "child_members",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("child_profile_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("relation", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("share_home", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["child_profile_id"], ["child_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("child_profile_id", "user_id"),
    )
    op.create_index(op.f("ix_child_members_child_profile_id"), "child_members", ["child_profile_id"], unique=False)
    op.create_index(op.f("ix_child_members_user_id"), "child_members", ["user_id"], unique=False)
    with op.batch_alter_table("characters") as batch:
        batch.add_column(sa.Column("child_profile_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("context", sa.String(length=10), nullable=True))
        batch.create_foreign_key(
            "fk_characters_child_profile_id", "child_profiles", ["child_profile_id"], ["id"], ondelete="CASCADE"
        )
        batch.create_index(op.f("ix_characters_child_profile_id"), ["child_profile_id"], unique=False)

    # 기존 자료 옮기기: 그림을 올린 계정마다 기본 아이 + 보호자 연결
    conn = op.get_bind()
    profiles = sa.table(
        "child_profiles", sa.column("id", sa.Uuid()), sa.column("consent_status", sa.String()),
        sa.column("created_by", sa.Uuid()), sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    members = sa.table(
        "child_members", sa.column("id", sa.Uuid()), sa.column("child_profile_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()), sa.column("relation", sa.String()), sa.column("status", sa.String()),
        sa.column("share_home", sa.Boolean()), sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    characters = sa.table("characters", sa.column("user_id", sa.Uuid()), sa.column("child_profile_id", sa.Uuid()))
    owners = [r[0] for r in conn.execute(
        sa.select(characters.c.user_id).where(characters.c.user_id.is_not(None)).distinct()
    )]
    now = datetime.now(UTC)
    for user_id in owners:
        child_id = uuid.uuid4()
        conn.execute(profiles.insert().values(
            id=child_id, consent_status="active", created_by=user_id, created_at=now, updated_at=now))
        conn.execute(members.insert().values(
            id=uuid.uuid4(), child_profile_id=child_id, user_id=user_id, relation="guardian", status="active",
            share_home=False, created_at=now, updated_at=now))
        conn.execute(characters.update().where(characters.c.user_id == user_id).values(child_profile_id=child_id))


def downgrade() -> None:
    with op.batch_alter_table("characters") as batch:
        batch.drop_index(op.f("ix_characters_child_profile_id"))
        batch.drop_constraint("fk_characters_child_profile_id", type_="foreignkey")
        batch.drop_column("context")
        batch.drop_column("child_profile_id")
    op.drop_index(op.f("ix_child_members_user_id"), table_name="child_members")
    op.drop_index(op.f("ix_child_members_child_profile_id"), table_name="child_members")
    op.drop_table("child_members")
    op.drop_table("child_profiles")
