create temporary table duplicate_trade_map (
  duplicate_id bigint primary key,
  canonical_id bigint not null
);

insert into duplicate_trade_map(duplicate_id,canonical_id)
select record.id,duplicates.canonical_id
from trade_records record
join (
  select user_id,stock_id,side,price,quantity,traded_at,min(id) canonical_id
  from trade_records
  group by user_id,stock_id,side,price,quantity,traded_at
  having count(*) > 1
) duplicates on record.user_id=duplicates.user_id
  and record.stock_id=duplicates.stock_id
  and record.side=duplicates.side
  and record.price=duplicates.price
  and record.quantity=duplicates.quantity
  and record.traded_at=duplicates.traded_at
where record.id<>duplicates.canonical_id;

update trade_import_records links
join duplicate_trade_map mapping on links.trade_record_id=mapping.duplicate_id
set links.trade_record_id=mapping.canonical_id;

update trade_imports imports
join duplicate_trade_map mapping on imports.trade_record_id=mapping.duplicate_id
set imports.trade_record_id=mapping.canonical_id;

update trade_attachments attachments
join duplicate_trade_map mapping on attachments.trade_record_id=mapping.duplicate_id
set attachments.trade_record_id=mapping.canonical_id;

delete records from trade_records records
join duplicate_trade_map mapping on records.id=mapping.duplicate_id;

drop temporary table duplicate_trade_map;
