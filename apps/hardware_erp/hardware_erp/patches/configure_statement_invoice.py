"""Create private statement-conversion tables and seed a generic profile."""

import json

from hardware_erp.statement_invoice.profiles import DEFAULT


def execute():
    import frappe

    frappe.db.sql_ddl("""
        CREATE TABLE IF NOT EXISTS hardware_erp_stmt_profile (
            profile_id VARCHAR(64) PRIMARY KEY,
            name VARCHAR(140) NOT NULL, name_en VARCHAR(140) NOT NULL,
            config_json LONGTEXT NOT NULL, template_file_rel VARCHAR(255),
            template_sha256 CHAR(64), is_active TINYINT NOT NULL DEFAULT 1,
            updated_by VARCHAR(140) NOT NULL, updated_at DATETIME(6) NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    frappe.db.sql_ddl("""
        CREATE TABLE IF NOT EXISTS hardware_erp_stmt_batch (
            batch_id VARCHAR(64) PRIMARY KEY, profile_id VARCHAR(64) NOT NULL,
            profile_json LONGTEXT NOT NULL, pdf_manifest_json LONGTEXT NOT NULL,
            generation CHAR(32) NOT NULL, invoice_prefix VARCHAR(32) NOT NULL,
            invoice_date VARCHAR(8) NOT NULL, batch_tag VARCHAR(32) NOT NULL,
            enable_dual_verify TINYINT NOT NULL, skip_existing TINYINT NOT NULL,
            status VARCHAR(24) NOT NULL, progress_stage VARCHAR(64),
            progress_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
            progress_done INT NOT NULL DEFAULT 0, progress_total INT NOT NULL DEFAULT 0,
            summary_json LONGTEXT, error_message TEXT,
            statement_file_rel VARCHAR(255) NOT NULL, template_file_rel VARCHAR(255) NOT NULL,
            zip_file_rel VARCHAR(255), created_by VARCHAR(140) NOT NULL,
            created_at DATETIME(6) NOT NULL, finished_at DATETIME(6),
            KEY stmt_batch_owner_time (created_by, created_at),
            KEY stmt_batch_expiry (finished_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    frappe.db.sql_ddl("""
        CREATE TABLE IF NOT EXISTS hardware_erp_stmt_batch_item (
            id BIGINT AUTO_INCREMENT PRIMARY KEY, batch_id VARCHAR(64) NOT NULL,
            sort_order INT NOT NULL, statement_sequence INT, po_no VARCHAR(64),
            pdf_filename VARCHAR(255), invoice_no VARCHAR(64), output_filename VARCHAR(255),
            vessel VARCHAR(255), line_count INT, pdf_total DECIMAL(18,2),
            statement_total DECIMAL(18,2), xlsx_total DECIMAL(18,2),
            status VARCHAR(32) NOT NULL, dual_verify_status VARCHAR(32),
            notes TEXT NOT NULL, output_file_rel VARCHAR(255),
            source_sha256 CHAR(64), output_sha256 CHAR(64), dual_json LONGTEXT,
            KEY stmt_item_batch_sort (batch_id, sort_order)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    frappe.db.sql("""
        INSERT IGNORE INTO hardware_erp_stmt_profile
            (profile_id, name, name_en, config_json, updated_by, updated_at)
        VALUES (%s, %s, %s, %s, 'Administrator', UTC_TIMESTAMP(6))
    """, (DEFAULT["profileId"], DEFAULT["name"], DEFAULT["nameEn"], json.dumps(DEFAULT, ensure_ascii=False)))
