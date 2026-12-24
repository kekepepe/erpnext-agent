"""Prepare stock control for existing sites."""


def execute():
    from hardware_erp.inventory_control import ensure_all_baseline

    ensure_all_baseline()
