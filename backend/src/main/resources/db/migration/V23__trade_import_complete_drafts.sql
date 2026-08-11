alter table trade_imports add column trades_json json;
update trade_imports set trades_json = json_array(fields_json) where trades_json is null;
alter table trade_imports modify trades_json json not null;
