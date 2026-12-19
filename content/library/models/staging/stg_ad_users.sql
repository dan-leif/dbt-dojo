-- One row per AD user account, cleaned: readable names, a tidy department,
-- yes/no flags from the userAccountControl bits, real dates from FILETIME numbers.
with source as (
    select * from {{ source('ad', 'raw_ad_users') }}
),

departments as (
    select * from {{ ref('department_map') }}
)

select
    lower(s.objectGUID)                                   as user_guid,
    lower(s.sAMAccountName)                               as account_name,
    nullif(trim(s.displayName), '')                       as display_name,
    nullif(trim(s.title), '')                             as job_title,
    d.department                                          as department,
    nullif(trim(s.physicalDeliveryOfficeName), '')        as office,
    case when left(lower(s.sAMAccountName), 4) = 'svc_'
         then 'service' else 'person' end                 as account_type,
    cast(case when (s.userAccountControl & 2) = 0
              then 1 else 0 end as bit)                   as is_enabled,
    cast(case when (s.userAccountControl & 65536) <> 0
              then 1 else 0 end as bit)                   as password_never_expires,
    s.whenCreated                                         as created_at,
    s.whenChanged                                         as changed_at,
    case
        when s.lastLogonTimestamp is null
          or s.lastLogonTimestamp in (0, 9223372036854775807) then null
        else dateadd(second, cast(s.lastLogonTimestamp / 10000000 - 11644473600 as int),
                     cast('1970-01-01' as datetime2(0)))
    end                                                   as last_logon_at,
    s._loaded_at                                          as loaded_at
from source s
left join departments d
    on d.raw_value = lower(trim(s.department))
