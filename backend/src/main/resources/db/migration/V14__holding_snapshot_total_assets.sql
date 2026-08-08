alter table holding_snapshots
  add column total_assets decimal(18,4),
  add column total_assets_estimated boolean not null default false;

update holding_snapshots snapshots
join (
  select snapshot_id,sum(market_value) market_value,sum(position_pct) position_pct
  from holding_snapshot_items
  where position_pct is not null
  group by snapshot_id
  having sum(position_pct) > 0
) totals on totals.snapshot_id=snapshots.id
set snapshots.total_assets=totals.market_value*100/totals.position_pct,
    snapshots.total_assets_estimated=true
where snapshots.total_assets is null;
