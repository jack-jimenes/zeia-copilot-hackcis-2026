begin;

create table if not exists public.users (
    id uuid primary key,
    name text not null,
    company text not null,
    email text not null unique check (email = lower(email)),
    password_hash text not null,
    created_at timestamptz not null default now()
);

create table if not exists public.sites (
    owner_id uuid not null references public.users(id) on delete cascade,
    site_id uuid not null,
    name text not null,
    archetype text not null,
    plan_key text,
    plan_type text,
    deleting boolean not null default false,
    created_at timestamptz not null default now(),
    primary key (owner_id, site_id)
);

create table if not exists public.site_floors (
    owner_id uuid not null,
    site_id uuid not null,
    floor_id text not null,
    label text not null,
    asset_key text,
    primary key (owner_id, site_id, floor_id),
    foreign key (owner_id, site_id) references public.sites on delete cascade
);

create table if not exists public.circuit_catalog (
    owner_id uuid not null,
    site_id uuid not null,
    circuit_id text not null,
    floor_id text,
    label text not null,
    area text not null,
    primary key (owner_id, site_id, circuit_id),
    foreign key (owner_id, site_id) references public.sites on delete cascade,
    foreign key (owner_id, site_id, floor_id) references public.site_floors
);

create index if not exists circuit_catalog_floor_idx
    on public.circuit_catalog (owner_id, site_id, floor_id);

create table if not exists public.invoices (
    owner_id uuid not null,
    site_id uuid not null,
    ym text not null check (ym ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    payload jsonb not null,
    asset_key text not null,
    primary key (owner_id, site_id, ym),
    foreign key (owner_id, site_id) references public.sites on delete cascade
);

create table if not exists public.approved_actions (
    owner_id uuid not null,
    site_id uuid not null,
    action_id text not null,
    approved boolean not null,
    primary key (owner_id, site_id, action_id),
    foreign key (owner_id, site_id) references public.sites on delete cascade
);

create table if not exists public.iot_live_state (
    owner_id uuid not null,
    site_id uuid not null,
    circuit_id text not null,
    observed_at timestamptz not null,
    metrics jsonb not null,
    primary key (owner_id, site_id, circuit_id),
    foreign key (owner_id, site_id, circuit_id) references public.circuit_catalog on delete cascade
);

-- La misma instalación también actualiza una base que ya ejecutó el Bloque 2.
alter table public.sites add column if not exists silver_parquet_path text;
alter table public.sites add column if not exists data_status text not null default 'PROYECCIÓN · POR VALIDAR';
alter table public.sites add column if not exists history_summary jsonb not null default '{}'::jsonb;
alter table public.sites add column if not exists history_write_id uuid;
alter table public.sites add column if not exists history_write_until timestamptz;
alter table public.sites add column if not exists cad_review_assignments jsonb not null default '{}'::jsonb;
alter table public.sites add column if not exists telemetry_linked boolean not null default false;
alter table public.sites add column if not exists telemetry_observed_at timestamptz;
alter table public.sites add column if not exists telemetry_snapshot jsonb;
alter table public.site_floors add column if not exists floor_number integer check (floor_number between 1 and 8);
alter table public.site_floors add column if not exists image_storage_path text;
alter table public.site_floors add column if not exists metrics jsonb not null default '{}'::jsonb;
create unique index if not exists site_floors_number_idx on public.site_floors (owner_id, site_id, floor_number);
alter table public.circuit_catalog add column if not exists raw_code text;
alter table public.circuit_catalog add column if not exists normalized_code text;
alter table public.circuit_catalog add column if not exists equipment_type text;
alter table public.circuit_catalog add column if not exists parent_code text;
alter table public.users add column if not exists is_demo boolean not null default false;
alter table public.users add column if not exists access_enabled boolean not null default true;
create unique index if not exists users_single_demo_idx on public.users (is_demo) where is_demo;

-- El JWT de la aplicación se valida en FastAPI. Solo su rol de servidor usa la Data API.
alter table public.users enable row level security;
alter table public.sites enable row level security;
alter table public.site_floors enable row level security;
alter table public.circuit_catalog enable row level security;
alter table public.invoices enable row level security;
alter table public.approved_actions enable row level security;
alter table public.iot_live_state enable row level security;

revoke all on public.users, public.sites, public.site_floors, public.circuit_catalog,
    public.invoices, public.approved_actions, public.iot_live_state from public, anon, authenticated;
grant select, insert on public.users to service_role;
grant select, insert, update, delete on public.sites, public.site_floors, public.circuit_catalog,
    public.invoices, public.approved_actions, public.iot_live_state to service_role;

create or replace function public.zeia_assign_cad_element(
    p_owner uuid, p_site uuid, p_element text, p_assignment jsonb
) returns boolean language plpgsql security invoker set search_path = '' as $$
begin
    update public.sites
       set cad_review_assignments = cad_review_assignments || jsonb_build_object(p_element, p_assignment)
     where owner_id = p_owner and site_id = p_site and not deleting;
    return found;
end;
$$;
revoke all on function public.zeia_assign_cad_element(uuid, uuid, text, jsonb) from public, anon, authenticated;
grant execute on function public.zeia_assign_cad_element(uuid, uuid, text, jsonb) to service_role;

create or replace function public.zeia_create_site(
    p_owner uuid, p_site uuid, p_name text, p_archetype text,
    p_plan_key text, p_plan_type text, p_ym text, p_payload jsonb, p_asset_key text
) returns void language sql security invoker set search_path = '' as $$
    insert into public.sites (owner_id, site_id, name, archetype, plan_key, plan_type)
    values (p_owner, p_site, p_name, p_archetype, p_plan_key, p_plan_type);
    insert into public.invoices (owner_id, site_id, ym, payload, asset_key)
    values (p_owner, p_site, p_ym, p_payload, p_asset_key);
$$;

create or replace function public.zeia_put_invoice(
    p_owner uuid, p_site uuid, p_ym text, p_payload jsonb, p_asset_key text
) returns text language plpgsql security invoker set search_path = '' as $$
declare
    previous_key text;
begin
    perform 1 from public.sites
        where owner_id = p_owner and site_id = p_site and not deleting for update;
    if not found then
        return null;
    end if;
    select asset_key into previous_key from public.invoices
        where owner_id = p_owner and site_id = p_site and ym = p_ym;
    insert into public.invoices (owner_id, site_id, ym, payload, asset_key)
    values (p_owner, p_site, p_ym, p_payload, p_asset_key)
    on conflict (owner_id, site_id, ym) do update
        set payload = excluded.payload, asset_key = excluded.asset_key;
    return coalesce(previous_key, '');
end;
$$;

revoke all on function public.zeia_create_site(uuid, uuid, text, text, text, text, text, jsonb, text),
    public.zeia_put_invoice(uuid, uuid, text, jsonb, text) from public, anon, authenticated;
grant execute on function public.zeia_create_site(uuid, uuid, text, text, text, text, text, jsonb, text),
    public.zeia_put_invoice(uuid, uuid, text, jsonb, text) to service_role;

create or replace function public.zeia_create_site_catalog(
    p_owner uuid, p_site uuid, p_name text, p_archetype text, p_plan_key text, p_plan_type text,
    p_ym text, p_payload jsonb, p_asset_key text, p_floors jsonb, p_circuits jsonb
) returns void language sql security invoker set search_path = '' as $$
    select public.zeia_create_site(p_owner, p_site, p_name, p_archetype, p_plan_key, p_plan_type, p_ym, p_payload, p_asset_key);
    insert into public.site_floors (owner_id, site_id, floor_id, floor_number, label, image_storage_path)
    select p_owner, p_site, floor_number::text, floor_number, label, image_storage_path
        from jsonb_to_recordset(p_floors) as f(floor_number integer, label text, image_storage_path text);
    insert into public.circuit_catalog (owner_id, site_id, circuit_id, floor_id, label, area, raw_code, normalized_code, equipment_type)
    select p_owner, p_site, normalized_code, floor_number::text, friendly_name, area_id, raw_code, normalized_code, equipment_type
        from jsonb_to_recordset(p_circuits) as c(floor_number integer, friendly_name text, area_id text,
                                               raw_code text, normalized_code text, equipment_type text);
$$;

create or replace function public.zeia_claim_history(p_owner uuid, p_site uuid, p_write uuid)
returns boolean language sql security invoker set search_path = '' as $$
    with claimed as (
        update public.sites set history_write_id = p_write, history_write_until = now() + interval '5 minutes'
            where owner_id = p_owner and site_id = p_site and not deleting
              and (history_write_until is null or history_write_until < now())
            returning 1
    ) select exists(select 1 from claimed);
$$;

create or replace function public.zeia_apply_history(p_owner uuid, p_site uuid, p_write uuid, p_path text, p_summary jsonb)
returns boolean language plpgsql security invoker set search_path = '' as $$
begin
    update public.sites set silver_parquet_path = p_path, history_summary = p_summary,
        data_status = 'AUDITADO · HISTÓRICO', history_write_id = null, history_write_until = null
        where owner_id = p_owner and site_id = p_site and history_write_id = p_write and not deleting;
    if not found then return false; end if;
    update public.site_floors as f set metrics = coalesce(p_summary->'floors'->f.floor_id, '{}'::jsonb)
        where f.owner_id = p_owner and f.site_id = p_site;
    return true;
end;
$$;

create or replace function public.zeia_apply_history_catalog(
    p_owner uuid, p_site uuid, p_write uuid, p_path text, p_summary jsonb, p_floors jsonb, p_circuits jsonb
) returns boolean language plpgsql security invoker set search_path = '' as $$
begin
    if not public.zeia_apply_history(p_owner, p_site, p_write, p_path, p_summary) then
        return false;
    end if;

    insert into public.site_floors (owner_id, site_id, floor_id, floor_number, label, image_storage_path, metrics)
    select p_owner, p_site, f.floor_number::text, f.floor_number, f.label, f.image_storage_path,
        coalesce(p_summary->'floors'->f.floor_number::text, '{}'::jsonb)
    from jsonb_to_recordset(p_floors) as f(floor_number integer, label text, image_storage_path text)
    on conflict (owner_id, site_id, floor_number) do update
        set image_storage_path = coalesce(excluded.image_storage_path, site_floors.image_storage_path);

    if exists (
        select 1 from jsonb_to_recordset(p_floors) as f(floor_number integer, label text)
        join public.site_floors existing on existing.owner_id = p_owner and existing.site_id = p_site
            and existing.floor_number = f.floor_number
        where existing.label is distinct from f.label
    ) then
        raise exception 'Site floors changed during history processing' using errcode = '40001';
    end if;

    insert into public.circuit_catalog (owner_id, site_id, circuit_id, floor_id, label, area,
                                        raw_code, normalized_code, equipment_type, parent_code)
    select p_owner, p_site, c.normalized_code, c.floor_number::text, c.friendly_name, c.area_id,
        c.raw_code, c.normalized_code, c.equipment_type, c.parent_code
    from jsonb_to_recordset(p_circuits) as c(floor_number integer, friendly_name text, area_id text, raw_code text,
                                           normalized_code text, equipment_type text, parent_code text)
    on conflict (owner_id, site_id, circuit_id) do nothing;

    if exists (
        select 1 from jsonb_to_recordset(p_circuits) as c(normalized_code text, floor_number integer, area_id text, parent_code text)
        join public.circuit_catalog existing on existing.owner_id = p_owner and existing.site_id = p_site
            and existing.circuit_id = c.normalized_code
        where (existing.floor_id, existing.area, existing.parent_code)
            is distinct from (c.floor_number::text, c.area_id, c.parent_code)
    ) then
        raise exception 'Circuit catalog changed during history processing' using errcode = '40001';
    end if;
    return true;
end;
$$;

revoke all on function public.zeia_create_site_catalog(uuid,uuid,text,text,text,text,text,jsonb,text,jsonb,jsonb),
    public.zeia_claim_history(uuid,uuid,uuid), public.zeia_apply_history(uuid,uuid,uuid,text,jsonb),
    public.zeia_apply_history_catalog(uuid,uuid,uuid,text,jsonb,jsonb,jsonb)
    from public, anon, authenticated;
grant execute on function public.zeia_create_site_catalog(uuid,uuid,text,text,text,text,text,jsonb,text,jsonb,jsonb),
    public.zeia_claim_history(uuid,uuid,uuid), public.zeia_apply_history(uuid,uuid,uuid,text,jsonb),
    public.zeia_apply_history_catalog(uuid,uuid,uuid,text,jsonb,jsonb,jsonb)
    to service_role;

-- Cada sede conserva una instantánea. circuit_id referencia uno de sus circuitos
-- y metrics guarda el total, las lecturas por piso, las alertas y los contadores.
create or replace function public.zeia_accept_iot_block(
    p_owner uuid, p_site uuid, p_circuit text, p_virtual_at timestamptz, p_records integer, p_snapshot jsonb
) returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
    previous public.iot_live_state%rowtype;
    snapshot jsonb;
begin
    perform 1 from public.sites where owner_id = p_owner and site_id = p_site and not deleting for update;
    if not found then return jsonb_build_object('result', 'missing'); end if;
    select * into previous from public.iot_live_state where owner_id = p_owner and site_id = p_site
        order by observed_at desc limit 1;
    if previous.observed_at > p_virtual_at then return jsonb_build_object('result', 'older'); end if;
    if previous.observed_at = p_virtual_at then
        return jsonb_build_object('result', 'duplicate', 'snapshot', previous.metrics);
    end if;
    snapshot := p_snapshot || jsonb_build_object(
        'blocks_received', coalesce((previous.metrics->>'blocks_received')::bigint, 0) + 1,
        'records_processed', coalesce((previous.metrics->>'records_processed')::bigint, 0) + p_records,
        'received_at', clock_timestamp()
    );
    delete from public.iot_live_state where owner_id = p_owner and site_id = p_site;
    insert into public.iot_live_state (owner_id, site_id, circuit_id, observed_at, metrics)
        values (p_owner, p_site, p_circuit, p_virtual_at, snapshot);
    return jsonb_build_object('result', 'accepted', 'snapshot', snapshot);
end;
$$;

create or replace function public.zeia_reset_iot(p_owner uuid, p_site uuid)
returns boolean language plpgsql security invoker set search_path = '' as $$
begin
    perform 1 from public.sites where owner_id = p_owner and site_id = p_site and not deleting for update;
    if not found then return false; end if;
    delete from public.iot_live_state where owner_id = p_owner and site_id = p_site;
    return true;
end;
$$;

revoke all on function public.zeia_accept_iot_block(uuid,uuid,text,timestamptz,integer,jsonb),
    public.zeia_reset_iot(uuid,uuid) from public, anon, authenticated;
grant execute on function public.zeia_accept_iot_block(uuid,uuid,text,timestamptz,integer,jsonb),
    public.zeia_reset_iot(uuid,uuid) to service_role;

-- Bucket privado. Si SUPABASE_BUCKET cambia, crea ese bucket privado en Storage.
insert into storage.buckets (id, name, public)
values ('zeia-assets', 'zeia-assets', false)
on conflict (id) do update set public = false;

commit;
