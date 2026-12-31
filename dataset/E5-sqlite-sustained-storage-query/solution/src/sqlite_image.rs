//! A small real SQLite table B-tree writer for the relational partial reference.
//! It serializes generic records and overflow chains, never a canned database.
use crate::{engine::Database,value::Value};
fn varint(mut v:u64)->Vec<u8>{
    if v>0x00ff_ffff_ffff_ffff {
        let mut out=vec![0;9];out[8]=v as u8;v>>=8;
        for i in (0..8).rev(){out[i]=(v as u8&127)|128;v>>=7;}return out
    }
    let mut out=vec![(v&127)as u8];v>>=7;
    while v!=0 {out.push((v as u8&127)|128);v>>=7;}out.reverse();out
}
fn record(values:&[Value],encoding:u32)->Vec<u8>{
    let mut types=vec![];let mut body=vec![];
    for v in values {
        let serial=match v {
            Value::Null=>0,
            Value::Int(n)=>{body.extend_from_slice(&n.to_be_bytes());6},
            Value::Real(n)=>{body.extend_from_slice(&n.to_bits().to_be_bytes());7},
            Value::Text(b)=>{let encoded=if encoding==1{b.clone()}else{
                String::from_utf8_lossy(b).encode_utf16().flat_map(|u|if encoding==2{u.to_le_bytes()}else{u.to_be_bytes()}).collect::<Vec<u8>>()};
                body.extend_from_slice(&encoded);13+2*encoded.len()as u64},
            Value::Blob(b)=>{body.extend_from_slice(b);12+2*b.len()as u64},
        };types.extend(varint(serial));
    }
    let mut n=types.len()+1;loop{let next=types.len()+varint(n as u64).len();if n==next{break}n=next}
    let mut out=varint(n as u64);out.extend(types);out.extend(body);out
}
struct Writer{pages:Vec<Vec<u8>>,page:usize,encoding:u32}
impl Writer{
    fn reserve(&mut self)->usize{self.pages.push(vec![0;self.page]);self.pages.len()}
    fn cell(&mut self,id:i64,payload:&[u8])->Vec<u8>{
        let max=self.page-35;let min=(self.page-12)*32/255-23;
        let mut local=payload.len();
        if local>max{local=min+(payload.len()-min)%(self.page-4);if local>max{local=min}}
        let mut cell=varint(payload.len()as u64);cell.extend(varint(id as u64));cell.extend(&payload[..local]);
        if local<payload.len(){
            let parts:Vec<_>=payload[local..].chunks(self.page-4).collect();
            let ids:Vec<_>=(0..parts.len()).map(|_|self.reserve()).collect();
            cell.extend_from_slice(&(ids[0]as u32).to_be_bytes());
            for(i,b)in parts.iter().enumerate(){let p=&mut self.pages[ids[i]-1];
                if i+1<ids.len(){p[..4].copy_from_slice(&(ids[i+1]as u32).to_be_bytes());}
                p[4..4+b.len()].copy_from_slice(b);
            }
        }cell
    }
    fn page(&mut self,id:usize,cells:&[Vec<u8>],right:Option<usize>){
        let off=if id==1{100}else{0};let header=if right.is_some(){12}else{8};let p=&mut self.pages[id-1];
        p[off]=if right.is_some(){5}else{13};p[off+3..off+5].copy_from_slice(&(cells.len()as u16).to_be_bytes());
        if let Some(r)=right{p[off+8..off+12].copy_from_slice(&(r as u32).to_be_bytes());}
        let mut end=self.page;
        for(i,cell)in cells.iter().enumerate(){end-=cell.len();p[end..end+cell.len()].copy_from_slice(cell);
            p[off+header+2*i..off+header+2*i+2].copy_from_slice(&(end as u16).to_be_bytes());}
        p[off+5..off+7].copy_from_slice(&(end as u16).to_be_bytes());
    }
    fn table(&mut self,root:usize,rows:&[(i64,Vec<Value>)])->Result<(),String>{
        let mut cells=vec![];
        for(id,v)in rows{cells.push((*id,self.cell(*id,&record(v,self.encoding))));}
        let root_space=self.page-if root==1{100}else{0};
        if 8+cells.iter().map(|(_,c)|c.len()+2).sum::<usize>()<=root_space{
            self.page(root,&cells.into_iter().map(|(_,c)|c).collect::<Vec<_>>(),None);return Ok(())
        }
        let mut children=vec![];let mut group=vec![];let mut used=8;let mut max_id=0;
        for(id,c)in cells{
            if !group.is_empty()&&used+c.len()+2>self.page{
                let page=self.reserve();self.page(page,&group,None);children.push((page,max_id));group.clear();used=8;
            }
            used+=c.len()+2;max_id=id;group.push(c);
        }
        if !group.is_empty(){let page=self.reserve();self.page(page,&group,None);children.push((page,max_id));}
        loop {
            let make=|items:&[(usize,i64)]|->Vec<Vec<u8>>{
                items[..items.len()-1].iter().map(|(p,id)|{let mut c=(*p as u32).to_be_bytes().to_vec();c.extend(varint(*id as u64));c}).collect()
            };
            let cs=make(&children);
            if 12+cs.iter().map(|c|c.len()+2).sum::<usize>()<=root_space {
                self.page(root,&cs,Some(children.last().unwrap().0));break
            }
            let mut next=vec![];
            for group in children.chunks(((self.page-12)/15).max(2)){let id=self.reserve();self.page(id,&make(group),Some(group.last().unwrap().0));next.push((id,group.last().unwrap().1));}
            children=next;
        }
        Ok(())
    }
}
fn quote(s:&str)->String{format!("\"{}\"",s.replace('"',"\"\""))}
pub fn serialize(db:&Database)->Result<Vec<u8>,String>{
    let page=db.properties.get("page_size").map(Value::int).unwrap_or(4096) as usize;
    let encoding=match db.properties.get("encoding").map(Value::string).as_deref(){Some("UTF-16le")=>2,Some("UTF-16be")=>3,_=>1};
    let mut w=Writer{pages:vec![],page,encoding};w.reserve();
    let roots:Vec<_>=db.tables.iter().map(|_|w.reserve()).collect();
    let mut schema=vec![];
    for((name,table),root)in db.tables.iter().zip(roots){
        let cols=table.columns.iter().map(|c|format!("{} {}{}",quote(&c.name),c.ty,
            if c.primary&&c.ty=="INTEGER"{" PRIMARY KEY"}else{""})).collect::<Vec<_>>().join(",");
        let sql=format!("CREATE TABLE {}({})",quote(name),cols);
        schema.push((schema.len()as i64+1,vec![Value::text("table"),Value::text(name),Value::text(name),Value::Int(root as i64),Value::text(sql)]));
        let mut rows:Vec<_>=table.rows.iter().map(|r|{
            let mut values=r.values.clone();
            for(i,c)in table.columns.iter().enumerate(){if c.primary&&c.ty=="INTEGER"{values[i]=Value::Null;}}
            (r.id,values)
        }).collect();rows.sort_by_key(|r|r.0);w.table(root,&rows)?;
    }
    w.table(1,&schema)?;
    let count=w.pages.len() as u32;
    let p=&mut w.pages[0];p[..16].copy_from_slice(b"SQLite format 3\0");
    p[16..18].copy_from_slice(&(if page==65536{1}else{page as u16}).to_be_bytes());p[18]=1;p[19]=1;p[21]=64;p[22]=32;p[23]=32;
    for(at,v)in[(24,1u32),(28,count),(40,1),(44,4),(56,encoding),(92,1),(96,3046001)]{p[at..at+4].copy_from_slice(&v.to_be_bytes());}
    Ok(w.pages.concat())
}
