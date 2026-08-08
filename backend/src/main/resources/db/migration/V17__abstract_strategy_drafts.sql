-- 仅提炼附件中的多维评价与递进门控思想；阈值和组合规则均为 TraderOS 独立设计。
insert into strategy_configs(owner_user_id, strategy_key, name, status, draft_json)
select id, 'seven-dimension-dynamic-score', '七维动态评分系统（抽象版）', 'DRAFT', cast('{
  "key":"seven-dimension-dynamic-score","version":1,"minimumDataQuality":0.75,
  "description":"TraderOS 独立抽象策略。七维仅使用当前可验证的行情代理，不包含附件中的财务、资金或消息面业务逻辑。",
  "indicators":[
    {"id":"environment_2h","plugin":"price_to_sma","timeframe":"2h","params":{"window":20}},
    {"id":"structure_15m","plugin":"rate_of_change","timeframe":"15m","params":{"window":12}},
    {"id":"trigger_5m","plugin":"rate_of_change","timeframe":"5m","params":{"window":6}},
    {"id":"momentum_1d","plugin":"rate_of_change","timeframe":"1d","params":{"window":20}},
    {"id":"volume_1d","plugin":"volume_ratio","timeframe":"1d","params":{"window":20}},
    {"id":"volatility_1d","plugin":"normalized_range","timeframe":"1d","params":{"window":14}},
    {"id":"discipline_5m","plugin":"ma_proximity","timeframe":"5m","params":{"window":20}}
  ],
  "dimensions":[
    {"id":"environment","weight":20,"components":[{"indicator":"environment_2h","transform":{"type":"linear","min":-0.08,"max":0.10}}]},
    {"id":"structure","weight":15,"components":[{"indicator":"structure_15m","transform":{"type":"linear","min":-0.04,"max":0.06}}]},
    {"id":"trigger","weight":10,"components":[{"indicator":"trigger_5m","transform":{"type":"linear","min":-0.025,"max":0.035}}]},
    {"id":"momentum","weight":20,"components":[{"indicator":"momentum_1d","transform":{"type":"linear","min":-0.15,"max":0.25}}]},
    {"id":"volume","weight":10,"components":[{"indicator":"volume_1d","transform":{"type":"linear","min":0.6,"max":1.8}}]},
    {"id":"stability","weight":15,"components":[{"indicator":"volatility_1d","transform":{"type":"inverse_linear","min":0.03,"max":0.22}}]},
    {"id":"discipline","weight":10,"components":[{"indicator":"discipline_5m","transform":{"type":"inverse_linear","min":0.002,"max":0.06}}]}
  ],
  "rules":[
    {"id":"environment-damage","priority":100,"when":{"fact":"indicator.environment_2h","op":"lt","value":-0.04},"then":[{"action":"block_conclusion","reason":"higher_timeframe_environment_damaged"}]},
    {"id":"excessive-volatility","priority":90,"when":{"fact":"indicator.volatility_1d","op":"gt","value":0.18},"then":[{"action":"set_permission","value":"OBSERVE"},{"action":"limit_position","value":5},{"action":"reduce_confidence","value":0.75}]},
    {"id":"balanced-plan","priority":50,"when":{"all":[{"fact":"score.total","op":"gte","value":70},{"fact":"indicator.environment_2h","op":"gte","value":0}]},"then":[{"action":"set_permission","value":"PLAN_ALLOWED"},{"action":"limit_position","value":15}]}
  ]
}' as json)
from users where username='admin'
  and not exists (select 1 from strategy_configs where owner_user_id=users.id and strategy_key='seven-dimension-dynamic-score');

insert into strategy_configs(owner_user_id, strategy_key, name, status, draft_json)
select id, 'three-stage-timeframe-gate', '三级周期门控策略（抽象版）', 'DRAFT', cast('{
  "key":"three-stage-timeframe-gate","version":1,"minimumDataQuality":0.75,
  "description":"2小时环境、15分钟结构、5分钟触发的递进门控；规则和阈值由 TraderOS 独立设计。",
  "indicators":[
    {"id":"environment_2h","plugin":"price_to_sma","timeframe":"2h","params":{"window":20}},
    {"id":"environment_momentum_2h","plugin":"rate_of_change","timeframe":"2h","params":{"window":12}},
    {"id":"structure_15m","plugin":"price_to_sma","timeframe":"15m","params":{"window":20}},
    {"id":"structure_momentum_15m","plugin":"rate_of_change","timeframe":"15m","params":{"window":8}},
    {"id":"trigger_5m","plugin":"rate_of_change","timeframe":"5m","params":{"window":5}},
    {"id":"trigger_volume_5m","plugin":"volume_ratio","timeframe":"5m","params":{"window":20}},
    {"id":"chase_distance_5m","plugin":"ma_proximity","timeframe":"5m","params":{"window":20}}
  ],
  "dimensions":[
    {"id":"environment_gate","weight":45,"components":[
      {"indicator":"environment_2h","weight":0.6,"transform":{"type":"linear","min":-0.06,"max":0.08}},
      {"indicator":"environment_momentum_2h","weight":0.4,"transform":{"type":"linear","min":-0.06,"max":0.10}}
    ]},
    {"id":"structure_gate","weight":35,"components":[
      {"indicator":"structure_15m","weight":0.55,"transform":{"type":"linear","min":-0.04,"max":0.06}},
      {"indicator":"structure_momentum_15m","weight":0.45,"transform":{"type":"linear","min":-0.035,"max":0.05}}
    ]},
    {"id":"trigger_gate","weight":20,"components":[
      {"indicator":"trigger_5m","weight":0.4,"transform":{"type":"linear","min":-0.02,"max":0.03}},
      {"indicator":"trigger_volume_5m","weight":0.3,"transform":{"type":"linear","min":0.7,"max":1.8}},
      {"indicator":"chase_distance_5m","weight":0.3,"transform":{"type":"inverse_linear","min":0.003,"max":0.05}}
    ]}
  ],
  "rules":[
    {"id":"environment-veto","priority":100,"when":{"any":[{"fact":"indicator.environment_2h","op":"lt","value":-0.035},{"fact":"indicator.environment_momentum_2h","op":"lt","value":-0.05}]},"then":[{"action":"block_conclusion","reason":"environment_gate_failed"}]},
    {"id":"structure-defense","priority":90,"when":{"fact":"indicator.structure_momentum_15m","op":"lt","value":-0.025},"then":[{"action":"set_permission","value":"OBSERVE"},{"action":"limit_position","value":5}]},
    {"id":"avoid-chasing","priority":80,"when":{"fact":"indicator.chase_distance_5m","op":"gt","value":0.04},"then":[{"action":"set_permission","value":"OBSERVE"},{"action":"reduce_confidence","value":0.7}]},
    {"id":"three-gates-aligned","priority":50,"when":{"all":[{"fact":"indicator.environment_2h","op":"gte","value":0},{"fact":"indicator.structure_momentum_15m","op":"gte","value":0},{"fact":"indicator.trigger_5m","op":"gte","value":0}]},"then":[{"action":"set_permission","value":"PLAN_ALLOWED"},{"action":"limit_position","value":10}]}
  ]
}' as json)
from users where username='admin'
  and not exists (select 1 from strategy_configs where owner_user_id=users.id and strategy_key='three-stage-timeframe-gate');

insert into strategy_configs(owner_user_id, strategy_key, name, status, draft_json)
select id, 'multi-timeframe-volume-confirmation', '多周期量价共振策略（抽象版）', 'DRAFT', cast('{
  "key":"multi-timeframe-volume-confirmation","version":1,"minimumDataQuality":0.75,
  "description":"以日线方向、15分钟延续、5分钟量价确认交叉验证；不推断主力意图。",
  "indicators":[
    {"id":"daily_trend","plugin":"price_to_sma","timeframe":"1d","params":{"window":20}},
    {"id":"daily_momentum","plugin":"rate_of_change","timeframe":"1d","params":{"window":20}},
    {"id":"daily_volume","plugin":"volume_ratio","timeframe":"1d","params":{"window":20}},
    {"id":"medium_momentum","plugin":"rate_of_change","timeframe":"15m","params":{"window":10}},
    {"id":"short_momentum","plugin":"rate_of_change","timeframe":"5m","params":{"window":6}},
    {"id":"short_volume","plugin":"volume_ratio","timeframe":"5m","params":{"window":20}},
    {"id":"short_distance","plugin":"ma_proximity","timeframe":"5m","params":{"window":20}}
  ],
  "dimensions":[
    {"id":"direction","weight":45,"components":[
      {"indicator":"daily_trend","weight":0.55,"transform":{"type":"linear","min":-0.10,"max":0.15}},
      {"indicator":"daily_momentum","weight":0.45,"transform":{"type":"linear","min":-0.15,"max":0.25}}
    ]},
    {"id":"continuation","weight":25,"components":[{"indicator":"medium_momentum","transform":{"type":"linear","min":-0.04,"max":0.06}}]},
    {"id":"volume_confirmation","weight":20,"components":[
      {"indicator":"daily_volume","weight":0.4,"transform":{"type":"linear","min":0.6,"max":1.8}},
      {"indicator":"short_volume","weight":0.6,"transform":{"type":"linear","min":0.7,"max":2.0}}
    ]},
    {"id":"execution","weight":10,"components":[
      {"indicator":"short_momentum","weight":0.5,"transform":{"type":"linear","min":-0.025,"max":0.035}},
      {"indicator":"short_distance","weight":0.5,"transform":{"type":"inverse_linear","min":0.003,"max":0.06}}
    ]}
  ],
  "rules":[
    {"id":"daily-direction-veto","priority":100,"when":{"all":[{"fact":"indicator.daily_trend","op":"lt","value":-0.04},{"fact":"indicator.daily_momentum","op":"lt","value":-0.08}]},"then":[{"action":"block_conclusion","reason":"daily_direction_failed"}]},
    {"id":"price-without-volume","priority":90,"when":{"all":[{"fact":"indicator.short_momentum","op":"gt","value":0.02},{"fact":"indicator.short_volume","op":"lt","value":0.9}]},"then":[{"action":"set_permission","value":"OBSERVE"},{"action":"reduce_confidence","value":0.75}]},
    {"id":"chase-control","priority":80,"when":{"fact":"indicator.short_distance","op":"gt","value":0.045},"then":[{"action":"set_permission","value":"OBSERVE"},{"action":"limit_position","value":5}]},
    {"id":"volume-price-aligned","priority":50,"when":{"all":[{"fact":"indicator.daily_trend","op":"gte","value":0},{"fact":"indicator.medium_momentum","op":"gte","value":0},{"fact":"indicator.short_momentum","op":"gte","value":0},{"fact":"indicator.short_volume","op":"gte","value":1}]},"then":[{"action":"set_permission","value":"PLAN_ALLOWED"},{"action":"limit_position","value":12}]}
  ]
}' as json)
from users where username='admin'
  and not exists (select 1 from strategy_configs where owner_user_id=users.id and strategy_key='multi-timeframe-volume-confirmation');
