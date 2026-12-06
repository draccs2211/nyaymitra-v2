"""case file chunks: per-page text spans and encrypted embeddings for searching a case's files

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-06 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0006'
down_revision: Union[str, None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('case_file_chunks',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('file_id', sa.String(), nullable=False),
    sa.Column('page_no', sa.Integer(), nullable=False),
    sa.Column('start_char', sa.Integer(), nullable=False),
    sa.Column('end_char', sa.Integer(), nullable=False),
    sa.Column('embedding_enc', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['file_id'], ['case_files.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('case_file_chunks', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_case_file_chunks_file_id'), ['file_id'], unique=False)



def downgrade() -> None:
    with op.batch_alter_table('case_file_chunks', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_case_file_chunks_file_id'))

    op.drop_table('case_file_chunks')
