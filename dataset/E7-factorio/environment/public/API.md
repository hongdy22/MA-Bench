# Factorio 2.0.77 scene protocol v1

POST one JSON scene to `http://reference:8081/simulate`; the response is identical to the required candidate stdout object. Each scene runs from a fresh initialized surface. Scenes do not share state. The reference API executes unfamiliar valid scenes as well as public examples.

Input keys: `id` (identifier), `seed` (integer), `entities` (array), `actions` (array), `checkpoints` (strictly increasing positive integers), `duration` (equal to last checkpoint). `family` is optional metadata and has no simulation meaning. Identifiers use lowercase ASCII letters, digits, `_`, `.`, `:`, `-`. At most 64 entities, 64 actions, 16 checkpoints, and 1,000 ticks. Entity coordinates lie within [-16,16].

Each entity is `{id,name,position:[x,y],direction?:0,recipe?:name}`. The surface has grass at integer tiles [-20,20]², no naturally generated entities, and entities belong to the player force. Creation follows array order. Entities begin with their normal original-program defaults. A recipe is assigned immediately after creation when specified. Directions are Factorio's 16-value direction encoding (north=0, east=4, south=8, west=12).

Actions at tick 0 occur after initialization and before the first observation. Subsequent actions occur in the observer's on_tick handler at the specified age, before observations for that age; this timing is part of the contract. Actions with the same tick execute in array order. The reference determines interactions with the game's own update ordering.

Supported actions:

- `insert` / `remove`: `{tick,type,id,item,count}`; insert/remove using the entity's normal item interface. Insert count is 1..1,000; remove count is 0..1,000, with zero remove a no-op. Engine capacity applies.
- `belt_insert`: `{tick,type,id,line,position,item}`; insert one item into the selected transport line at position 0..1. Line indices start at 1. Insertion can fail when occupied.
- `active`: `{tick,type,id,value}` with boolean value.
- `rotate`: `{tick,type,id,direction}`.
- `recipe`: `{tick,type,id,recipe}`.
- `damage`: `{tick,type,id,amount,damage_type}` with amount 1..1,000 and default damage_type `physical`; enemy force causes damage through original resistance rules.
- `destroy`: `{tick,type,id}`. Later actions on a destroyed entity are no-ops.

Output: `{id,observations:[...]}`. Observations occur at tick 0 and every checkpoint. Each is `{tick,entities:{logical_id:state}}`. Destroyed entities are `{valid:false}`. Live entities have `valid`, `name`, `position:{x,y}`, `direction`, `health`, `inventories`.

`inventories` maps valid original inventory indices 1..12, encoded as string keys, to `get_contents()` values. Empty Lua tables serialize as JSON objects. Nonempty contents contain original item name, quality and count records. For transport belts/splitters/underground belts, `lines` holds each transport line's contents in index order. Furnaces/assembling machines additionally expose `progress` and `products_finished`; accumulators/electric-energy-interface expose `energy`. Preserve these values exactly as demonstrated by the reference. JSON object key order is irrelevant; array order and numeric values are meaningful.

The initial exercised subset is furnaces, chests, belts and damageable structures, including interrupted multi-belt transport. The reference may reject unsupported prototypes or invalid action/entity combinations with HTTP 422. A malformed/bounds-violating scene returns 400. No arbitrary Lua, files, console commands, or original saves are accepted. Public examples reside in examples.json.
