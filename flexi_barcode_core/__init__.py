# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import logging

from . import models

_logger = logging.getLogger(__name__)


def _flexi_barcode_post_init(env):
    """Give the superuser and the administrator the Flexi Barcode manager group.

    This used to be a ``users`` value in the group's XML record. Some
    third-party apps override ``res.groups.write`` and read the HTTP request
    there (menu-hiding apps calling ``load_menus``); during an install there is
    no request and the whole install failed. Here the link is written first
    and such an add-on's follow-up error is logged instead of aborting.
    """
    group = env.ref('flexi_barcode_core.group_barcode_manager', raise_if_not_found=False)
    if not group:
        return
    users = env['res.users']
    for xmlid in ('base.user_root', 'base.user_admin'):
        users |= env.ref(xmlid, raise_if_not_found=False) or env['res.users']
    if not users:
        return
    field = 'user_ids' if 'user_ids' in group._fields else 'users'
    try:
        group.sudo().write({field: [(4, user.id) for user in users]})
    except RuntimeError:
        # The link is stored by the core write; only an override after it failed.
        _logger.warning(
            'Flexi Barcode: an add-on failed after adding the administrator to the manager group '
            '(no HTTP request during install). The group membership was kept.'
        )
