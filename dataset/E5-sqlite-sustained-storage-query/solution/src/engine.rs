//! In-memory relational engine. Unsupported storage and grammar are explicit errors.
use crate::syntax::*;
use crate::value::{Value, Result, unary, binary, builtin};
use std::collections::BTreeMap;
use std::cmp::Ordering;
#[derive(Clone,Debug)]
pub struct Row {pub id:i64,pub values:Vec<Value>}
#[derive(Clone,Debug)]
pub struct Table {pub columns:Vec<Column>,pub rows:Vec<Row>}
#[derive(Default)]
pub struct Database {pub tables:BTreeMap<String,Table>,pub changes:i64,pub total:i64,pub rowid:i64,pub transaction:Option<BTreeMap<String,Table>>,pub savepoints:Vec<(String,BTreeMap<String,Table>)>,pub properties:BTreeMap<String,Value>}
#[derive(Clone,Default)]
pub struct Output {pub columns:Vec<(String,String)>,pub rows:Vec<Vec<Value>>}
fn column_index(cols:&[Column],name:&str)->Option<usize>{let short=name.rsplit('.').next().unwrap_or(name);cols.iter().position(|c|c.name.eq_ignore_ascii_case(short))}
fn aggregate(e:&Expr)->bool{match e{
    Expr::Call(n,a)=>matches!(n.as_str(),"count"|"sum"|"total"|"avg"|"group_concat")||matches!(n.as_str(),"min"|"max")&&a.len()==1||a.iter().any(aggregate),
    Expr::Unary(_,e)|Expr::Cast(e,_)=>aggregate(e),Expr::Binary(_,a,b)=>aggregate(a)||aggregate(b),Expr::In(e,a,_)=>aggregate(e)||a.iter().any(aggregate),
    Expr::Case(a,b)=>aggregate(b)||a.iter().any(|(a,b)|aggregate(a)||aggregate(b)),_=>false
}}
fn eval(e:&Expr,cols:&[Column],row:&Row,params:&[Value],group:Option<&[Row]>)->Result<Value>{
    use Value::*;
    match e {
        Expr::Val(v)=>Ok(v.clone()),Expr::Param(i)=>Ok(params.get(*i).cloned().unwrap_or(Null)),Expr::Star=>Err("misuse of *".into()),
        Expr::Column(n)=>if let Some(i)=column_index(cols,n){Ok(row.values.get(i).cloned().unwrap_or(Null))}else if matches!(n.to_ascii_lowercase().as_str(),"rowid"|"_rowid_"|"oid"){Ok(Int(row.id))}else{Err(format!("no such column: {n}"))},
        Expr::Unary(op,a)=>unary(op,eval(a,cols,row,params,group)?),
        Expr::Binary(op,a,b)=>binary(op,eval(a,cols,row,params,group)?,eval(b,cols,row,params,group)?),
        Expr::Cast(e,ty)=>{let v=eval(e,cols,row,params,group)?;if v==Null{return Ok(v)}let t=ty.to_ascii_uppercase();Ok(if t.contains("INT"){Int(v.int())}else if t.contains("TEXT")||t.contains("CHAR")||t.contains("CLOB"){Text(v.bytes())}else if t.contains("REAL")||t.contains("FLOA")||t.contains("DOUB"){Real(v.real())}else if t.contains("BLOB")||t.is_empty(){Blob(v.bytes())}else{v.numeric().affinity("NUMERIC")})},
        Expr::In(e,a,neg)=>{let v=eval(e,cols,row,params,group)?;let mut null=v==Null&&!a.is_empty();let mut found=false;for e in a{let x=eval(e,cols,row,params,group)?;if x==Null{null=true}else if v!=Null&&v.compare(&x)==Ordering::Equal{found=true;break}}Ok(if found{Int((!*neg) as i64)}else if null{Null}else{Int(*neg as i64)})},
        Expr::Case(branches,otherwise)=>{for (c,v) in branches{if eval(c,cols,row,params,group)?.truth()==Some(true){return eval(v,cols,row,params,group)}}eval(otherwise,cols,row,params,group)},
        Expr::Call(n,args)=>{
            let is_agg=matches!(n.as_str(),"count"|"sum"|"total"|"avg"|"group_concat")||matches!(n.as_str(),"min"|"max")&&args.len()==1;
            if is_agg {let rows=group.ok_or("misuse of aggregate function")?;let mut values=vec![];for r in rows{let v=if matches!(args.first(),Some(Expr::Star)){Int(1)}else{eval(args.first().ok_or("wrong number of arguments")?,cols,r,params,None)?};if v!=Null{values.push(v)}}
                return Ok(match n.as_str(){"count"=>Int(values.len() as i64),"min"|"max"=>values.into_iter().reduce(|a,b|if (a.compare(&b)==Ordering::Greater)==(n=="min"){b}else{a}).unwrap_or(Null),
                    "group_concat"=>if values.is_empty(){Null}else{let sep=if args.len()>1{eval(&args[1],cols,row,params,None)?.string()}else{",".into()};Value::text(values.iter().map(Value::string).collect::<Vec<_>>().join(&sep))},
                    _=>{if values.is_empty(){if n=="total"{Real(0.0)}else{Null}}else{
                        let mut sum=Int(0);for v in &values{sum=binary("+",sum,v.clone())?}
                        if n=="avg"{Real(sum.real()/values.len() as f64)}else if n=="total"{Real(sum.real())}else{sum}
                    }}
                });
            }
            // Lazy functions do not evaluate unused branches.
            if n=="coalesce"||n=="ifnull"{for a in args{let v=eval(a,cols,row,params,group)?;if v!=Null{return Ok(v)}}return Ok(Null)}
            let a=args.iter().map(|e|eval(e,cols,row,params,group)).collect::<Result<Vec<_>>>()?;builtin(n,&a)
        }
    }
}
fn validate(e:&Expr,cols:&[Column])->Result<()>{match e{
    Expr::Column(n)=>if column_index(cols,n).is_none()&&!matches!(n.to_ascii_lowercase().as_str(),"rowid"|"oid"|"_rowid_"){return Err(format!("no such column: {n}"))},
    Expr::Call(n,a)=>{if !matches!(n.as_str(),"abs"|"round"|"length"|"upper"|"lower"|"unicode"|"char"|"replace"|"trim"|"ltrim"|"rtrim"|"substr"|"substring"|"instr"|"min"|"max"|"count"|"sum"|"total"|"avg"|"group_concat"|"typeof"|"coalesce"|"ifnull"|"nullif"|"quote"|"hex"|"zeroblob"){return Err(format!("no such function: {n}"))}for e in a{validate(e,cols)?}},
    Expr::Unary(_,e)|Expr::Cast(e,_)=>validate(e,cols)?,Expr::Binary(_,a,b)=>{validate(a,cols)?;validate(b,cols)?},Expr::In(e,a,_)=>{validate(e,cols)?;for e in a{validate(e,cols)?}},
    Expr::Case(a,b)=>{for (a,b) in a{validate(a,cols)?;validate(b,cols)?}validate(b,cols)?},_=>{}
}Ok(())}
fn expand(items:&[Item],cols:&[Column])->Vec<Item>{items.iter().flat_map(|i|if matches!(i.expr,Expr::Star){cols.iter().map(|c|Item{expr:Expr::Column(c.name.clone()),name:c.name.clone()}).collect::<Vec<_>>()}else{vec![i.clone()]}).collect()}
fn metadata(items:&[Item],cols:&[Column])->Result<Vec<(String,String)>>{expand(items,cols).iter().map(|i|{validate(&i.expr,cols)?;let ty=if let Expr::Column(n)=&i.expr{column_index(cols,n).map(|i|cols[i].ty.clone()).unwrap_or("INTEGER".into())}else{String::new()};Ok((i.name.clone(),ty))}).collect()}
fn project(items:&[Item],cols:&[Column],row:&Row,p:&[Value],g:Option<&[Row]>)->Result<Vec<Value>>{expand(items,cols).iter().map(|i|eval(&i.expr,cols,row,p,g)).collect()}
fn matches(filter:&Option<Expr>,cols:&[Column],r:&Row,p:&[Value])->Result<bool>{Ok(match filter{Some(e)=>eval(e,cols,r,p,None)?.truth()==Some(true),None=>true})}
impl Database{
    fn table(&self,n:&str)->Result<&Table>{self.tables.get(&n.to_ascii_lowercase()).ok_or(format!("no such table: {n}"))}
    fn source_columns(&self,s:&Option<Source>)->Result<Vec<Column>>{match s{None=>Ok(vec![]),Some(Source::Table(n))=>Ok(self.table(n)?.columns.clone()),Some(Source::Query(q))=>Ok(self.describe(&Stmt::Select((**q).clone()))?.into_iter().map(|(name,ty)|Column{name,ty,primary:false,default:None}).collect())}}
    pub fn describe(&self,s:&Stmt)->Result<Vec<(String,String)>>{match s{
        Stmt::Pragma(n,v)=>if matches!(n.as_str(),"page_size"|"encoding"){Ok(if v.is_none(){vec![(n.clone(),String::new())]}else{vec![]})}else{Err(format!("pragma {n} is not implemented by partial engine"))},
        Stmt::Select(q)=>{let cols=self.source_columns(&q.source)?;if let Some(e)=&q.filter{validate(e,&cols)?}for e in &q.group{validate(e,&cols)?}metadata(&q.items,&cols)},
        Stmt::Insert(n,_,_,i)|Stmt::Update(n,_,_,i)|Stmt::Delete(n,_,i)=>metadata(i,&self.table(n)?.columns),
        Stmt::Create(n,_)=>if self.tables.contains_key(&n.to_ascii_lowercase()){Err(format!("table {n} already exists"))}else{Ok(vec![])},_=>Ok(vec![])
    }}
    fn query(&self,q:&Select,p:&[Value])->Result<Output>{
        let cols=self.source_columns(&q.source)?;
        let rows=match &q.source{None=>vec![Row{id:0,values:vec![]}],Some(Source::Table(n))=>self.table(n)?.rows.clone(),Some(Source::Query(s))=>self.query(s,p)?.rows.into_iter().enumerate().map(|(i,values)|Row{id:i as i64+1,values}).collect()};
        let mut filtered=vec![];for r in rows{if matches(&q.filter,&cols,&r,p)?{filtered.push(r)}}
        let aggregated=!q.group.is_empty()||q.items.iter().any(|i|aggregate(&i.expr));
        let mut groups:Vec<(Vec<Value>,Vec<Row>)>=vec![];
        if aggregated{if q.group.is_empty(){groups.push((vec![],filtered))}else{for r in filtered{let key=q.group.iter().map(|e|eval(e,&cols,&r,p,None)).collect::<Result<Vec<_>>>()?;if let Some((_,g))=groups.iter_mut().find(|(k,_)|*k==key){g.push(r)}else{groups.push((key,vec![r]))}}}}
        else{groups=filtered.into_iter().map(|r|(vec![],vec![r])).collect()}
        let columns=metadata(&q.items,&cols)?;let items=expand(&q.items,&cols);
        let empty=Row{id:0,values:vec![Value::Null;cols.len()]};let mut projected=vec![];
        for (_,g) in groups {let row=g.first().unwrap_or(&empty);let group=if aggregated{Some(g.as_slice())}else{None};
            if let Some(e)=&q.having{if eval(e,&cols,row,p,group)?.truth()!=Some(true){continue}}
            let vals=project(&items,&cols,row,p,group)?;
            if q.distinct&&projected.iter().any(|(v,_):&(Vec<Value>,Vec<Value>)|*v==vals){continue}
            let mut keys=vec![];for (e,_) in &q.order{let index=match e{Expr::Val(Value::Int(n)) if *n>0=>Some(*n as usize-1),Expr::Column(n)=>items.iter().position(|i|i.name.eq_ignore_ascii_case(n)),_=>None};keys.push(if let Some(i)=index{vals.get(i).cloned().ok_or("ORDER BY term out of range")?}else{eval(e,&cols,row,p,group)?})}
            projected.push((vals,keys));
        }
        projected.sort_by(|a,b|{for (i,(_,desc)) in q.order.iter().enumerate(){let c=a.1[i].compare(&b.1[i]);if c!=Ordering::Equal{return if *desc{c.reverse()}else{c}}}Ordering::Equal});
        let off=q.offset.as_ref().map(|e|eval(e,&[],&empty,p,None)).transpose()?.map(|v|v.int().max(0) as usize).unwrap_or(0);
        let limit=q.limit.as_ref().map(|e|eval(e,&[],&empty,p,None)).transpose()?.map(|v|if v.int()<0{usize::MAX}else{v.int() as usize}).unwrap_or(usize::MAX);
        Ok(Output{columns,rows:projected.into_iter().skip(off).take(limit).map(|(v,_)|v).collect()})
    }
    pub fn run(&mut self,s:&Stmt,p:&[Value])->Result<Output>{
        let columns=self.describe(s)?;let mut out=Output{columns,rows:vec![]};
        match s {
            Stmt::Select(q)=>return self.query(q,p),
            Stmt::Pragma(n,arg)=>{
                if let Some(e)=arg{
                    let v=eval(e,&[],&Row{id:0,values:vec![]},p,None)?;
                    if self.tables.is_empty(){
                        if n=="page_size"{let k=v.int();if (512..=65536).contains(&k)&&(k as u64).is_power_of_two(){self.properties.insert(n.clone(),Value::Int(k));}}
                        else{let enc=v.string().to_ascii_lowercase().replace('-',"");let value=match enc.as_str(){"utf8"=>"UTF-8","utf16"|"utf16le"=>"UTF-16le","utf16be"=>"UTF-16be",_=>return Err("unsupported encoding".into())};
                            self.properties.insert(n.clone(),Value::text(value));}
                    }
                }else{
                    out.rows.push(vec![self.properties.get(n).cloned().unwrap_or_else(||if n=="page_size"{Value::Int(4096)}else{Value::text("UTF-8")})]);
                }
            },
            Stmt::Create(n,cols)=>{self.tables.insert(n.to_ascii_lowercase(),Table{columns:cols.clone(),rows:vec![]});},
            Stmt::Drop(n)=>{if self.tables.remove(&n.to_ascii_lowercase()).is_none(){return Err(format!("no such table: {n}"))}},
            Stmt::Insert(n,names,rows,items)=>{
                let mut t=self.table(n)?.clone();let indices=if names.is_empty(){(0..t.columns.len()).collect::<Vec<_>>()}else{names.iter().map(|n|column_index(&t.columns,n).ok_or(format!("table {n} has no column named {n}"))).collect::<Result<Vec<_>>>()?};
                let mut last=self.rowid;for r in rows {if r.len()!=indices.len(){return Err(format!("table {n} has {} columns but {} values were supplied",t.columns.len(),r.len()))}
                    let empty=Row{id:0,values:vec![]};let mut values=t.columns.iter().map(|c|c.default.as_ref().map(|e|eval(e,&[],&empty,p,None)).unwrap_or(Ok(Value::Null))).collect::<Result<Vec<_>>>()?;
                    for (i,e) in indices.iter().zip(r){values[*i]=eval(e,&[],&empty,p,None)?.affinity(&t.columns[*i].ty)}
                    let mut id=t.rows.iter().map(|r|r.id).max().unwrap_or(0).max(0).checked_add(1).ok_or("database or disk is full")?;
                    if let Some(i)=t.columns.iter().position(|c|c.primary&&c.ty=="INTEGER"){if values[i]==Value::Null{values[i]=Value::Int(id)}else{id=values[i].int();values[i]=Value::Int(id)}if t.rows.iter().any(|r|r.id==id){return Err(format!("UNIQUE constraint failed: {n}.{}",t.columns[i].name))}}
                    let row=Row{id,values};if !items.is_empty(){out.rows.push(project(items,&t.columns,&row,p,None)?)}last=id;t.rows.push(row);
                }
                t.rows.sort_by_key(|r|r.id);self.tables.insert(n.to_ascii_lowercase(),t);self.rowid=last;self.changes=rows.len() as i64;self.total+=self.changes;
            },
            Stmt::Update(n,sets,filter,items)=>{
                let mut t=self.table(n)?.clone();let mut changed=0;
                for row in &mut t.rows{if !matches(filter,&t.columns,row,p)?{continue}let old=row.clone();
                    for (name,e) in sets{let i=column_index(&t.columns,name).ok_or(format!("no such column: {name}"))?;row.values[i]=eval(e,&t.columns,&old,p,None)?.affinity(&t.columns[i].ty);if t.columns[i].primary&&t.columns[i].ty=="INTEGER"{row.id=row.values[i].int()}}
                    if !items.is_empty(){out.rows.push(project(items,&t.columns,row,p,None)?)}changed+=1;
                }t.rows.sort_by_key(|r|r.id);self.tables.insert(n.to_ascii_lowercase(),t);self.changes=changed;self.total+=changed;
            },
            Stmt::Delete(n,filter,items)=>{
                let mut t=self.table(n)?.clone();let mut keep=vec![];let mut changed=0;for row in t.rows{if matches(filter,&t.columns,&row,p)?{if !items.is_empty(){out.rows.push(project(items,&t.columns,&row,p,None)?)}changed+=1}else{keep.push(row)}}t.rows=keep;self.tables.insert(n.to_ascii_lowercase(),t);self.changes=changed;self.total+=changed;
            },
            Stmt::Begin=>{if self.transaction.is_some(){return Err("cannot start a transaction within a transaction".into())}self.transaction=Some(self.tables.clone())},
            Stmt::Commit=>{if self.transaction.take().is_none(){return Err("cannot commit - no transaction is active".into())}self.savepoints.clear()},
            Stmt::Rollback=>{self.tables=self.transaction.take().ok_or("cannot rollback - no transaction is active")?;self.savepoints.clear()},
            Stmt::Savepoint(n)=>{if self.transaction.is_none(){self.transaction=Some(self.tables.clone())}self.savepoints.push((n.to_ascii_lowercase(),self.tables.clone()))},
            Stmt::RollbackTo(n)|Stmt::Release(n)=>{let i=self.savepoints.iter().rposition(|(name,_)|name.eq_ignore_ascii_case(n)).ok_or(format!("no such savepoint: {n}"))?;
                if matches!(s,Stmt::RollbackTo(_)){self.tables=self.savepoints[i].1.clone();self.savepoints.truncate(i+1)}else{self.savepoints.truncate(i)}
            },
        }Ok(out)
    }
}
