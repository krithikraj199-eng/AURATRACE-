"""Database access layer for AURA TRACE."""

from app.models.users import (
    PUBLIC_REGISTRATION_ROLES,
    VALID_APPROVAL_STATUSES,
    VALID_ROLES,
    count_administrators,
    create_user,
    get_user_by_email,
    get_user_by_id,
    list_users_by_role,
    set_user_active_status,
    set_user_approval_status,
    verify_user_password,
)
from app.models.herbs import (
    create_collection_record,
    create_herb,
    create_herb_batch,
    get_batch_by_code,
    get_batch_by_id,
    get_herb_by_id,
    update_batch_stock,
)
from app.models.supply_chain import (
    record_custody_transfer,
    record_processing,
    record_quality_report,
)
from app.models.products import (
    add_product_ingredient,
    create_product,
    get_product_with_ingredients,
    register_qr_code,
)
from app.models.blockchain_records import (
    create_blockchain_transaction,
    log_audit_event,
    update_blockchain_transaction_status,
)

__all__ = [
    "PUBLIC_REGISTRATION_ROLES",
    "VALID_APPROVAL_STATUSES",
    "VALID_ROLES",
    "count_administrators",
    "create_user",
    "get_user_by_email",
    "get_user_by_id",
    "list_users_by_role",
    "set_user_active_status",
    "set_user_approval_status",
    "verify_user_password",
    "create_herb",
    "get_herb_by_id",
    "create_herb_batch",
    "get_batch_by_code",
    "get_batch_by_id",
    "create_collection_record",
    "update_batch_stock",
    "record_custody_transfer",
    "record_processing",
    "record_quality_report",
    "create_product",
    "add_product_ingredient",
    "get_product_with_ingredients",
    "register_qr_code",
    "create_blockchain_transaction",
    "update_blockchain_transaction_status",
    "log_audit_event",
]
