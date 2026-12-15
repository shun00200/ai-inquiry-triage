"""Initial inquiry and classification tables."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "inquiries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("source_message_id", sa.String(128), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.UniqueConstraint("source", "source_message_id", name="uq_inquiry_source_message"),
        sa.CheckConstraint(
            "status IN ('processing','classified','review_required','reviewed')",
            name="ck_inquiry_status",
        ),
    )
    op.create_table(
        "classification_results",
        sa.Column(
            "inquiry_id",
            sa.Uuid(),
            sa.ForeignKey("inquiries.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("model_version", sa.String(100)),
        sa.Column("rule_version", sa.String(30), nullable=False),
        sa.Column("category", sa.String(20)),
        sa.Column("urgency", sa.String(10)),
        sa.Column("category_probability", sa.Float()),
        sa.Column("urgency_probability", sa.Float()),
        sa.Column("category_confidence", sa.Float()),
        sa.Column("urgency_confidence", sa.Float()),
        sa.Column("suggested_department", sa.String(80)),
        sa.Column("department", sa.String(80), nullable=False),
        sa.Column("requires_review", sa.Boolean(), nullable=False),
        sa.Column("review_reasons", sa.JSON(), nullable=False),
        sa.Column("final_category", sa.String(20)),
        sa.Column("final_urgency", sa.String(10)),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "category_probability IS NULL OR category_probability BETWEEN 0 AND 1",
            name="ck_category_probability",
        ),
        sa.CheckConstraint(
            "urgency_probability IS NULL OR urgency_probability BETWEEN 0 AND 1",
            name="ck_urgency_probability",
        ),
    )


def downgrade():
    op.drop_table("classification_results")
    op.drop_table("inquiries")
