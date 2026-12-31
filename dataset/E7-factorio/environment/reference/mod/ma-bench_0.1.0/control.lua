-- Author-only adapter. Executes bounded declarative scenes; never supplied to candidates.
local cases=require('cases')
local entities={}
local surface=nil
local index=0
local age=0
local observations={}
local function snapshot()
 local result={tick=age,entities={}}
 for id,e in pairs(entities) do
  local row={valid=e.valid}
  if e.valid then
   row.name=e.name;row.position={x=e.position.x,y=e.position.y};row.direction=e.direction;row.health=e.health
   row.inventories={}
   for i=1,12 do
    local ok,inv=pcall(function() return e.get_inventory(i) end)
    if ok and inv then row.inventories[tostring(i)]=inv.get_contents() end
   end
   if e.type=='transport-belt' or e.type=='splitter' or e.type=='underground-belt' then
    row.lines={}
    for i=1,e.get_max_transport_line_index() do row.lines[i]=e.get_transport_line(i).get_contents() end
   end
   if e.type=='furnace' or e.type=='assembling-machine' then row.progress=e.crafting_progress;row.products_finished=e.products_finished end
   if e.type=='accumulator' or e.type=='electric-energy-interface' then row.energy=e.energy end
  end
  result.entities[id]=row
 end
 return result
end
local function act(a)
 local e=entities[a.id]
 if not e or not e.valid then return end
 if a.type=='insert' then e.insert{name=a.item,count=a.count}
 elseif a.type=='remove' then if a.count>0 then e.remove_item{name=a.item,count=a.count} end
 elseif a.type=='destroy' then e.destroy()
 elseif a.type=='rotate' then e.direction=a.direction
 elseif a.type=='active' then e.active=a.value
 elseif a.type=='recipe' then e.set_recipe(a.recipe)
 elseif a.type=='belt_insert' then e.get_transport_line(a.line).insert_at(a.position,{name=a.item,count=1})
 elseif a.type=='damage' then e.damage(a.amount,game.forces.enemy,a.damage_type or 'physical')
 end
end
local function begin_case()
 index=index+1
 if index>#cases then helpers.write_file('done.txt','done',false);return false end
 if surface then game.delete_surface(surface) end
 surface=game.create_surface('bench-'..index,{width=64,height=64,seed=cases[index].seed,autoplace_controls={},default_enable_all_autoplace_controls=false})
 surface.request_to_generate_chunks({0,0},1);surface.force_generate_chunk_requests()
 for _,e in pairs(surface.find_entities()) do e.destroy() end
 local tiles={};for x=-20,20 do for y=-20,20 do tiles[#tiles+1]={name='grass-1',position={x,y}} end end
 surface.set_tiles(tiles)
 entities={};age=0;observations={}
 for _,spec in ipairs(cases[index].entities) do
  local e=surface.create_entity{name=spec.name,position=spec.position,direction=spec.direction or 0,force='player',raise_built=false}
  if not e then error('Cannot create '..spec.id) end
  entities[spec.id]=e
  if spec.recipe then e.set_recipe(spec.recipe) end
 end
 for _,a in ipairs(cases[index].actions) do if a.tick==0 then act(a) end end
 observations[#observations+1]=snapshot()
 return true
end
script.on_init(function() storage.started=false end)
script.on_event(defines.events.on_tick,function()
 if index>#cases then return end
 if not storage.started then storage.started=true;begin_case();return end
 age=age+1
 local c=cases[index]
 for _,a in ipairs(c.actions) do if a.tick==age then act(a) end end
 for _,t in ipairs(c.checkpoints) do if t==age then observations[#observations+1]=snapshot() end end
 if age==c.duration then
  helpers.write_file('observations.jsonl',helpers.table_to_json({id=c.id,observations=observations})..'\n',true)
  begin_case()
 end
end)
