alter table analysis_results
  add column input_json json null after result_json,
  add column replayed_from_id bigint null after input_json,
  add key idx_analysis_replayed_from (replayed_from_id),
  add constraint fk_analysis_replayed_from foreign key (replayed_from_id) references analysis_results(id);
