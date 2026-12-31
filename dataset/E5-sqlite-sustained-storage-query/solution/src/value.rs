//! SQL storage classes and scalar evaluation. No foreign SQL implementation.
use std::cmp::Ordering;

#[derive(Clone, Debug, PartialEq)]
pub enum Value { Null, Int(i64), Real(f64), Text(Vec<u8>), Blob(Vec<u8>) }
pub type Result<T> = std::result::Result<T, String>;
impl Value {
    pub fn text(s: impl AsRef<[u8]>) -> Self { Self::Text(s.as_ref().to_vec()) }
    pub fn kind(&self) -> i32 { match self { Self::Null=>5,Self::Int(_)=>1,Self::Real(_)=>2,Self::Text(_)=>3,Self::Blob(_)=>4 } }
    pub fn bytes(&self) -> Vec<u8> { match self {
        Self::Null=>vec![],Self::Int(n)=>n.to_string().into_bytes(),
        Self::Real(n)=>{let mut s=n.to_string();if !s.contains('.') && !s.contains('e'){s.push_str(".0");}s.into_bytes()},
        Self::Text(b)|Self::Blob(b)=>b.clone(),
    }}
    pub fn string(&self) -> String {String::from_utf8_lossy(&self.bytes()).into_owned()}
    pub fn numeric(&self) -> Self { match self {
        Self::Text(_)|Self::Blob(_)=>{let s=self.string();let s=s.trim_start();
            let mut end=0;for (i,c) in s.char_indices(){if c.is_ascii_digit() || matches!(c,'+'|'-'|'.'|'e'|'E'){end=i+1}else{break}}
            while end>0 {let p=&s[..end];if let Ok(i)=p.parse::<i64>(){return Self::Int(i)}if let Ok(f)=p.parse::<f64>(){return Self::Real(f)}end-=1;}
            Self::Int(0)},_=>self.clone()
    }}
    pub fn int(&self) -> i64 {match self.numeric(){Self::Int(n)=>n,Self::Real(n)=>n as i64,_=>0}}
    pub fn real(&self) -> f64 {match self.numeric(){Self::Int(n)=>n as f64,Self::Real(n)=>n,_=>0.0}}
    pub fn truth(&self) -> Option<bool> {if *self==Self::Null{None}else{Some(self.real()!=0.0)}}
    pub fn affinity(self, ty: &str) -> Self {
        let ty=ty.to_ascii_uppercase();
        if self==Self::Null || ty.is_empty() || ty.contains("BLOB") {return self}
        if ty.contains("CHAR")||ty.contains("CLOB")||ty.contains("TEXT") {
            return if matches!(self,Self::Int(_)|Self::Real(_)){Self::Text(self.bytes())}else{self};
        }
        let numeric=match &self {Self::Text(b)=>{
            let s=String::from_utf8_lossy(b);let s=s.trim();
            if let Ok(i)=s.parse::<i64>(){Self::Int(i)}else if let Ok(f)=s.parse::<f64>(){Self::Real(f)}else{return self}
        },Self::Blob(_)=>return self,_=>self};
        if ty.contains("REAL")||ty.contains("FLOA")||ty.contains("DOUB"){return Self::Real(numeric.real())}
        match numeric {Self::Real(f) if f.is_finite() && f>=i64::MIN as f64 && f<(i64::MAX as f64) && f.fract()==0.0=>Self::Int(f as i64),x=>x}
    }
    pub fn compare(&self, other:&Self) -> Ordering {
        match (self,other) {
            (Self::Int(a),Self::Int(b))=>a.cmp(b),
            (Self::Int(_)|Self::Real(_),Self::Int(_)|Self::Real(_))=>self.real().partial_cmp(&other.real()).unwrap_or(Ordering::Equal),
            (Self::Text(a),Self::Text(b))|(Self::Blob(a),Self::Blob(b))=>a.cmp(b),
            _=>{fn rank(v:&Value)->i32{match v{Value::Null=>0,Value::Int(_)|Value::Real(_)=>1,Value::Text(_)=>2,Value::Blob(_)=>3}}rank(self).cmp(&rank(other))}
        }
    }
}
fn boolean(b:Option<bool>)->Value{b.map(|v|Value::Int(v as i64)).unwrap_or(Value::Null)}
pub fn unary(op:&str,v:Value)->Result<Value>{Ok(match op {
    "+"=>v,"-"=>match v.numeric(){Value::Null=>Value::Null,Value::Int(n)=>n.checked_neg().map(Value::Int).unwrap_or(Value::Real(-(n as f64))),x=>Value::Real(-x.real())},
    "~"=>if v==Value::Null{v}else{Value::Int(!v.int())},"NOT"=>boolean(v.truth().map(|x|!x)),_=>return Err(format!("unsupported unary operator: {op}"))
})}
pub fn binary(op:&str,a:Value,b:Value)->Result<Value>{
    use Value::*;
    if op=="IS" || op=="IS NOT" {return Ok(Int(((a==Null&&b==Null || a!=Null&&b!=Null&&a.compare(&b)==Ordering::Equal) ^ (op=="IS NOT")) as i64))}
    if op=="AND" {return Ok(boolean(match (a.truth(),b.truth()){(Some(false),_)|(_,Some(false))=>Some(false),(Some(true),Some(true))=>Some(true),_=>None}))}
    if op=="OR" {return Ok(boolean(match (a.truth(),b.truth()){(Some(true),_)|(_,Some(true))=>Some(true),(Some(false),Some(false))=>Some(false),_=>None}))}
    if a==Null || b==Null {return Ok(Null)}
    if op=="||" {let mut v=a.bytes();v.extend(b.bytes());return Ok(Text(v))}
    if matches!(op,"="|"=="|"!="|"<>"|"<"|">"|"<="|">=") {let c=a.compare(&b);return Ok(Int(match op{"="|"=="=>c==Ordering::Equal,"!="|"<>"=>c!=Ordering::Equal,"<"=>c==Ordering::Less,">"=>c==Ordering::Greater,"<="=>c!=Ordering::Greater,_=>c!=Ordering::Less} as i64))}
    let a=a.numeric();let b=b.numeric();
    let (x,y)=(a.int(),b.int());
    let both_int=matches!((&a,&b),(Int(_),Int(_)));
    Ok(match op {
        "+"|"-"|"*"=>{let n=if both_int{match op{"+"=>x.checked_add(y),"-"=>x.checked_sub(y),_=>x.checked_mul(y)}}else{None};
            n.map(Int).unwrap_or_else(||Real(match op{"+"=>a.real()+b.real(),"-"=>a.real()-b.real(),_=>a.real()*b.real()}))},
        "/"=>if b.real()==0.0{Null}else if both_int{x.checked_div(y).map(Int).unwrap_or(Real(a.real()/b.real()))}else{Real(a.real()/b.real())},
        "%"=>if y==0{Null}else{let n=if y== -1{0}else{x%y};if both_int{Int(n)}else{Real(n as f64)}},
        "&"=>Int(x&y),"|"=>Int(x|y),"<<"|">>"=>{let left=(op=="<<")^(y<0);let n=y.unsigned_abs();Int(if n>=64{if !left&&x<0{-1}else{0}}else if left{x.wrapping_shl(n as u32)}else{x>>n})},
        _=>return Err(format!("unsupported binary operator: {op}"))
    })
}
pub fn builtin(name:&str,a:&[Value])->Result<Value>{
    use Value::*;let name=name.to_ascii_lowercase();
    let x=a.first().cloned().unwrap_or(Null);
    match name.as_str(){
        "typeof"=>return Ok(Value::text(match x{Null=>"null",Int(_)=>"integer",Real(_)=>"real",Text(_)=>"text",Blob(_)=>"blob"})),
        "coalesce"|"ifnull"=>return Ok(a.iter().find(|v|**v!=Null).cloned().unwrap_or(Null)),
        "nullif"=>return Ok(if a.get(1).is_some_and(|v|x.compare(v)==Ordering::Equal){Null}else{x}),
        "quote"=>return Ok(Value::text(match x {Null=>"NULL".into(),Blob(b)=>format!("X'{}'",hex(&b)),Text(b)=>format!("'{}'",String::from_utf8_lossy(b.split(|b|*b==0).next().unwrap_or(&[])).replace('\'',"''")),_=>x.string()})),
        "hex"=>return Ok(Value::text(hex(&x.bytes()))),
        "zeroblob"=>{let n=x.int().max(0);if n>16*1024*1024{return Err("string or blob too big".into())}return Ok(Blob(vec![0;n as usize]))},
        "char"=>return Ok(Value::text(a.iter().map(|v|char::from_u32(v.int() as u32).unwrap_or('\u{fffd}')).collect::<String>())),
        _=>{}
    }
    if a.contains(&Null){return Ok(Null)}
    Ok(match name.as_str(){
        "abs"=>match x.numeric(){Int(i)=>Int(i.checked_abs().ok_or("integer overflow")?),v=>Real(v.real().abs())},
        "round"=>{let p=a.get(1).map(Value::int).unwrap_or(0).clamp(0,30) as usize;let f=x.real();Real(if p==0{f.round()}else{let scale=10f64.powi(p as i32);if f.abs()<4503599627370496.0{(f*scale).round()/scale}else{f}})},
        "length"=>Int(match &x{Blob(b)=>b.len(),_=>x.string().split('\0').next().unwrap_or("").chars().count()} as i64),
        "upper"=>Text(x.bytes().iter().map(|c|c.to_ascii_uppercase()).collect()),
        "lower"=>Text(x.bytes().iter().map(|c|c.to_ascii_lowercase()).collect()),
        "unicode"=>x.string().chars().next().map(|c|Int(c as i64)).unwrap_or(Null),
        "replace" if a.len()==3=>Value::text(x.string().replace(&a[1].string(),&a[2].string())),
        "trim"|"ltrim"|"rtrim"=>{let s=x.string();let chars=a.get(1).map(Value::string).unwrap_or(" ".into());let pred=|c|chars.contains(c);Value::text(match name.as_str(){"ltrim"=>s.trim_start_matches(pred),"rtrim"=>s.trim_end_matches(pred),_=>s.trim_matches(pred)})},
        "substr"|"substring" if a.len()>=2=>{
            let blob=matches!(x,Blob(_));let units:Vec<Vec<u8>>=if blob{x.bytes().iter().map(|b|vec![*b]).collect()}else{x.string().split('\0').next().unwrap_or("").chars().map(|c|c.to_string().into_bytes()).collect()};
            let len=units.len() as i64;let start=a[1].int();let mut count=a.get(2).map(Value::int).unwrap_or(i64::MAX/2);
            let mut pos=if start>0{start-1}else if start<0{len.saturating_add(start)}else{count=count.saturating_sub(1);0};
            if count<0{pos=pos.saturating_add(count);count=count.saturating_neg()}
            let end=pos.saturating_add(count).clamp(0,len);pos=pos.clamp(0,len);
            let b=if end<pos{vec![]}else{units[pos as usize..end as usize].concat()};if blob{Blob(b)}else{Text(b)}
        },
        "instr" if a.len()==2=>{let needle=a[1].bytes();let hay=x.bytes();let byte=if needle.is_empty(){Some(0)}else{hay.windows(needle.len()).position(|w|w==needle)};
            Int(byte.map(|n|if matches!((&x,&a[1]),(Blob(_),Blob(_))){n+1}else{String::from_utf8_lossy(&hay[..n]).chars().count()+1}).unwrap_or(0) as i64)},
        "min"|"max" if a.len()>1=>a.iter().cloned().reduce(|x,y|if (x.compare(&y)==Ordering::Greater)==(name=="min"){y}else{x}).unwrap_or(Null),
        _=>return Err(format!("no such function: {name}"))
    })
}
pub fn hex(b:&[u8])->String{b.iter().map(|b|format!("{b:02X}")).collect()}
