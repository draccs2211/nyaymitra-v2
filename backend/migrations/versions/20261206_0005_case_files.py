"""case files: uploaded documents/photos (encrypted), their page text, cases.closed_at

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06 10:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0005'
down_revision: Union[str, None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('case_files',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('case_id', sa.String(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('firm_id', sa.String(), nullable=True),
    sa.Column('name_enc', sa.Text(), nullable=False),
    sa.Column('media_type', sa.String(), nullable=False),
    sa.Column('size_bytes', sa.Integer(), nullable=False),
    sa.Column('storage_key', sa.String(), nullable=False),
    sa.Column('status', sa.String(), nullable=False),
    sa.Column('error', sa.String(), nullable=True),
    sa.Column('page_count', sa.Integer(), nullable=True),
    sa.Column('ocr_pages', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.Column('processed_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], ),
    sa.ForeignKeyConstraint(['firm_id'], ['firms.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('case_files', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_case_files_case_id'), ['case_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_case_files_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_case_files_firm_id'), ['firm_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_case_files_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_case_files_user_id'), ['user_id'], unique=False)

    op.create_table('case_file_pages',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('file_id', sa.String(), nullable=False),
    sa.Column('page_no', sa.Integer(), nullable=False),
    sa.Column('text_enc', sa.Text(), nullable=False),
    sa.Column('method', sa.String(), nullable=False),
    sa.Column('ocr_confidence', sa.Float(), nullable=True),
    sa.Column('char_count', sa.Integer(), nullable=False),
    sa.Column('edited', sa.Boolean(), nullable=False),
    sa.ForeignKeyConstraint(['file_id'], ['case_files.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('file_id', 'page_no', name='uq_case_file_pages_file_page')
    )
    with op.batch_alter_table('case_file_pages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_case_file_pages_file_id'), ['file_id'], unique=False)

    with op.batch_alter_table('cases', schema=None) as batch_op:
        batch_op.add_column(sa.Column('closed_at', sa.DateTime(), nullable=True))
        batch_op.create_index(batch_op.f('ix_cases_closed_at'), ['closed_at'], unique=False)
    # cases closed before this migration: retention counts from their last update
    op.execute("UPDATE cases SET closed_at = updated_at WHERE status = 'closed'")


def downgrade() -> None:
    with op.batch_alter_table('cases', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_cases_closed_at'))
        batch_op.drop_column('closed_at')

    with op.batch_alter_table('case_file_pages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_case_file_pages_file_id'))

    op.drop_table('case_file_pages')
    with op.batch_alter_table('case_files', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_case_files_user_id'))
        batch_op.drop_index(batch_op.f('ix_case_files_status'))
        batch_op.drop_index(batch_op.f('ix_case_files_firm_id'))
        batch_op.drop_index(batch_op.f('ix_case_files_created_at'))
        batch_op.drop_index(batch_op.f('ix_case_files_case_id'))

    op.drop_table('case_files')
