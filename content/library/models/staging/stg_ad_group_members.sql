-- One row per group + member. Distinguished names lower-cased so they join.
select
    lower(trim(group_distinguishedName))   as group_dn,
    lower(trim(member_distinguishedName))  as member_dn,
    _loaded_at                             as loaded_at
from {{ source('ad', 'raw_ad_group_members') }}
