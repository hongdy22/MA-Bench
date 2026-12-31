//! Token spans preserve SQLite's default expression column names.
use crate::value::{Value, Result};
#[derive(Clone,Debug)]
pub struct Token {pub text:String,pub start:usize,pub end:usize,pub quoted:bool}
pub fn tokenize(sql:&str)->Result<Vec<Token>>{
    let b=sql.as_bytes();let mut i=0;let mut out=vec![];
    while i<b.len(){let start=i;
        if b[i].is_ascii_whitespace(){i+=1;continue}
        if b[i..].starts_with(b"--"){while i<b.len()&&b[i]!=b'\n'{i+=1}continue}
        if b[i..].starts_with(b"/*"){i+=2;while i+1<b.len()&&!b[i..].starts_with(b"*/"){i+=1}i=(i+2).min(b.len());continue}
        let quoted=matches!(b[i],b'\''|b'"'|b'`'|b'[');
        if quoted {let end=if b[i]==b'['{b']'}else{b[i]};i+=1;loop{if i>=b.len(){return Err(format!("unrecognized token: \"{}\"",&sql[start..]))}if b[i]==end{i+=1;if i<b.len()&&b[i]==end&&end!=b']'{i+=1}else{break}}else{i+=1}}}
        else if b[i].is_ascii_digit() || b[i]==b'.'&&i+1<b.len()&&b[i+1].is_ascii_digit(){
            i+=1;while i<b.len(){if b[i].is_ascii_alphanumeric()||matches!(b[i],b'.'|b'_')||matches!(b[i],b'+'|b'-')&&matches!(b[i-1],b'e'|b'E'){i+=1}else{break}}
        }else if b[i].is_ascii_alphabetic()||b[i]==b'_'||b[i]>=128||matches!(b[i],b'?'|b':'|b'@'|b'$'){
            i+=1;while i<b.len()&&(b[i].is_ascii_alphanumeric()||b[i]==b'_'||b[i]>=128){i+=1}
        }else{i+=1;if i<b.len()&&matches!(&sql[start..=i],"<="|">="|"<>"|"!="|"=="|"<<"|">>"|"||"){i+=1}}
        out.push(Token{text:sql[start..i].into(),start,end:i,quoted});
    }Ok(out)
}
fn unquote(t:&str)->String{let b=t.as_bytes();if b.len()<2{return t.into()}let c=b[0] as char;t[1..t.len()-1].replace(&format!("{c}{c}"),&c.to_string())}
#[derive(Clone,Debug)]
pub enum Expr {Val(Value),Column(String),Param(usize),Unary(String,Box<Expr>),Binary(String,Box<Expr>,Box<Expr>),Call(String,Vec<Expr>),Cast(Box<Expr>,String),In(Box<Expr>,Vec<Expr>,bool),Case(Vec<(Expr,Expr)>,Box<Expr>),Star}
#[derive(Clone,Debug)]
pub struct Item {pub expr:Expr,pub name:String}
#[derive(Clone,Debug)]
pub struct Column {pub name:String,pub ty:String,pub primary:bool,pub default:Option<Expr>}
#[derive(Clone,Debug)]
pub struct Select {pub items:Vec<Item>,pub source:Option<Source>,pub filter:Option<Expr>,pub group:Vec<Expr>,pub having:Option<Expr>,pub order:Vec<(Expr,bool)>,pub limit:Option<Expr>,pub offset:Option<Expr>,pub distinct:bool}
#[derive(Clone,Debug)]
pub enum Source {Table(String),Query(Box<Select>)}
#[derive(Clone,Debug)]
pub enum Stmt {Select(Select),Pragma(String,Option<Expr>),Create(String,Vec<Column>),Insert(String,Vec<String>,Vec<Vec<Expr>>,Vec<Item>),Update(String,Vec<(String,Expr)>,Option<Expr>,Vec<Item>),Delete(String,Option<Expr>,Vec<Item>),Drop(String),Begin,Commit,Rollback,Savepoint(String),Release(String),RollbackTo(String)}
impl Stmt{pub fn readonly(&self)->bool{matches!(self,Self::Select(_)|Self::Begin|Self::Commit|Self::Rollback|Self::Savepoint(_)|Self::Release(_)|Self::RollbackTo(_))}}
pub struct Parser<'a>{sql:&'a str,t:Vec<Token>,i:usize,pub params:Vec<Option<String>>,depth:usize}
impl<'a> Parser<'a>{
    pub fn new(sql:&'a str)->Result<Self>{Ok(Self{sql,t:tokenize(sql)?,i:0,params:vec![],depth:0})}
    fn is(&self,s:&str)->bool{self.t.get(self.i).is_some_and(|t|!t.quoted&&t.text.eq_ignore_ascii_case(s))}
    fn eat(&mut self,s:&str)->bool{if self.is(s){self.i+=1;true}else{false}}
    fn need(&mut self,s:&str)->Result<()>{if self.eat(s){Ok(())}else{Err(self.error())}}
    fn error(&self)->String{self.t.get(self.i).map(|t|format!("near \"{}\": syntax error",t.text)).unwrap_or("incomplete input".into())}
    fn take(&mut self)->Result<Token>{let t=self.t.get(self.i).cloned().ok_or("incomplete input")?;self.i+=1;Ok(t)}
    fn ident(&mut self)->Result<String>{let t=self.take()?;if t.quoted{Ok(unquote(&t.text))}else if t.text.chars().next().is_some_and(|c|c.is_alphabetic()||c=='_'){Ok(t.text)}else{Err(format!("near \"{}\": syntax error",t.text))}}
    pub fn parse(&mut self)->Result<Option<(Stmt,usize)>>{
        while self.eat(";"){}if self.i==self.t.len(){return Ok(None)}
        let stmt=if self.eat("SELECT"){Stmt::Select(self.select()?)}
        else if self.eat("PRAGMA"){let mut name=self.ident()?.to_ascii_lowercase();
            if self.eat("."){if name!="main"{return Err("unknown database".into())}name=self.ident()?.to_ascii_lowercase();}
            let arg=if self.eat("="){Some(self.expr(0)?)}else if self.eat("("){let e=self.expr(0)?;self.need(")")?;Some(e)}else{None};
            Stmt::Pragma(name,arg)}
        else if self.eat("CREATE") {self.need("TABLE")?;let name=self.ident()?;self.need("(")?;let mut cols=vec![];
            loop{let name=self.ident()?;if cols.iter().any(|c:&Column|c.name.eq_ignore_ascii_case(&name)){return Err(format!("duplicate column name: {name}"))}
                let ty=if !self.is(",")&&!self.is(")")&&!self.is("PRIMARY")&&!self.is("DEFAULT"){self.ident()?.to_ascii_uppercase()}else{String::new()};
                let primary=if self.eat("PRIMARY"){self.need("KEY")?;true}else{false};
                let default=if self.eat("DEFAULT"){Some(self.expr(0)?)}else{None};
                cols.push(Column{name,ty,primary,default});if !self.eat(","){break}}
            self.need(")")?;Stmt::Create(name,cols)
        }else if self.eat("INSERT") {self.need("INTO")?;let name=self.ident()?;let mut cols=vec![];if self.eat("("){loop{cols.push(self.ident()?);if !self.eat(","){break}}self.need(")")?}
            self.need("VALUES")?;let mut rows=vec![];loop{self.need("(")?;rows.push(self.expr_list(")")?);if !self.eat(","){break}}
            Stmt::Insert(name,cols,rows,self.returning()?)
        }else if self.eat("UPDATE"){let name=self.ident()?;self.need("SET")?;let mut sets=vec![];loop{let c=self.ident()?;self.need("=")?;sets.push((c,self.expr(0)?));if !self.eat(","){break}}let filter=self.filter()?;Stmt::Update(name,sets,filter,self.returning()?)}
        else if self.eat("DELETE"){self.need("FROM")?;let name=self.ident()?;let filter=self.filter()?;Stmt::Delete(name,filter,self.returning()?)}
        else if self.eat("DROP"){self.need("TABLE")?;Stmt::Drop(self.ident()?)}
        else if self.eat("BEGIN"){self.eat("TRANSACTION");Stmt::Begin}
        else if self.eat("COMMIT")||self.eat("END"){self.eat("TRANSACTION");Stmt::Commit}
        else if self.eat("ROLLBACK"){self.eat("TRANSACTION");if self.eat("TO"){self.eat("SAVEPOINT");Stmt::RollbackTo(self.ident()?)}else{Stmt::Rollback}}
        else if self.eat("SAVEPOINT"){Stmt::Savepoint(self.ident()?)}
        else if self.eat("RELEASE"){self.eat("SAVEPOINT");Stmt::Release(self.ident()?)}else{return Err(self.error())};
        let end=if self.eat(";"){self.t[self.i-1].end}else if self.i==self.t.len(){self.sql.len()}else{return Err(self.error())};Ok(Some((stmt,end)))
    }
    fn filter(&mut self)->Result<Option<Expr>>{if self.eat("WHERE"){Ok(Some(self.expr(0)?))}else{Ok(None)}}
    fn returning(&mut self)->Result<Vec<Item>>{if self.eat("RETURNING"){self.items()}else{Ok(vec![])}}
    fn items(&mut self)->Result<Vec<Item>>{let mut items=vec![];loop{
        let start=self.t.get(self.i).ok_or("incomplete input")?.start;let expr=self.expr(0)?;
        let mut name=self.sql[start..self.t[self.i-1].end].to_string();
        if let Expr::Column(c)=&expr{name=c.rsplit('.').next().unwrap().into()}
        if self.eat("AS"){name=self.ident()?}
        items.push(Item{expr,name});if !self.eat(","){break}
    }Ok(items)}
    fn select(&mut self)->Result<Select>{
        let distinct=self.eat("DISTINCT");self.eat("ALL");let items=self.items()?;
        let source=if self.eat("FROM"){let s=if self.eat("("){self.need("SELECT")?;let s=Source::Query(Box::new(self.select()?));self.need(")")?;s}else{Source::Table(self.ident()?)};if self.eat("AS"){self.ident()?;}Some(s)}else{None};
        let filter=self.filter()?;let mut group=vec![];if self.eat("GROUP"){self.need("BY")?;loop{group.push(self.expr(0)?);if !self.eat(","){break}}}
        let having=if self.eat("HAVING"){Some(self.expr(0)?)}else{None};let mut order=vec![];
        if self.eat("ORDER"){self.need("BY")?;loop{let e=self.expr(0)?;let desc=self.eat("DESC");if !desc{self.eat("ASC");}order.push((e,desc));if !self.eat(","){break}}}
        let limit=if self.eat("LIMIT"){Some(self.expr(0)?)}else{None};let offset=if self.eat("OFFSET"){Some(self.expr(0)?)}else{None};
        Ok(Select{items,source,filter,group,having,order,limit,offset,distinct})
    }
    fn expr_list(&mut self,end:&str)->Result<Vec<Expr>>{let mut args=vec![];if self.eat(end){return Ok(args)}loop{args.push(self.expr(0)?);if !self.eat(","){break}}self.need(end)?;Ok(args)}
    pub fn expr(&mut self,min:u8)->Result<Expr>{
        self.depth+=1;if self.depth>128{return Err("expression tree is too large".into())}
        let t=self.take()?;let u=t.text.to_ascii_uppercase();let mut left=match u.as_str(){
            "("=>{let e=self.expr(0)?;self.need(")")?;e},"NULL"=>Expr::Val(Value::Null),"TRUE"=>Expr::Val(Value::Int(1)),"FALSE"=>Expr::Val(Value::Int(0)),
            "+"|"-"|"~"|"NOT"=>Expr::Unary(u.clone(),Box::new(self.expr(if u=="NOT"{3}else{12})?)),"*"=>Expr::Star,
            "CAST"=>{self.need("(")?;let e=self.expr(0)?;self.need("AS")?;let ty=self.ident()?;self.need(")")?;Expr::Cast(Box::new(e),ty)},
            "CASE"=>{let base=if !self.is("WHEN"){Some(self.expr(0)?)}else{None};let mut branches=vec![];while self.eat("WHEN"){let v=self.expr(0)?;let cond=if let Some(b)=&base{Expr::Binary("=".into(),Box::new(b.clone()),Box::new(v))}else{v};self.need("THEN")?;branches.push((cond,self.expr(0)?));}let default=if self.eat("ELSE"){self.expr(0)?}else{Expr::Val(Value::Null)};self.need("END")?;Expr::Case(branches,Box::new(default))},
            _=>{
                if t.text.starts_with('\''){Expr::Val(Value::text(unquote(&t.text)))}
                else if u=="X"&&self.t.get(self.i).is_some_and(|t|t.text.starts_with('\'')){let token=self.take()?;let h=unquote(&token.text);if h.len()%2!=0||!h.is_ascii(){return Err("invalid blob literal".into())}let mut b=vec![];for j in (0..h.len()).step_by(2){b.push(u8::from_str_radix(&h[j..j+2],16).map_err(|_|"invalid blob literal")?)}Expr::Val(Value::Blob(b))}
                else if t.text.starts_with(['?',':','@','$']){let index=if t.text.starts_with('?')&&t.text.len()>1{t.text[1..].parse::<usize>().map_err(|_|"invalid variable number")?}else if t.text!="?"{self.params.iter().position(|n|n.as_deref()==Some(&t.text)).map(|n|n+1).unwrap_or(self.params.len()+1)}else{self.params.len()+1};if index==0||index>250000{return Err("variable number must be between ?1 and ?250000".into())}self.params.resize(self.params.len().max(index),None);if t.text!="?"{self.params[index-1]=Some(t.text)}Expr::Param(index-1)}
                else if t.text.as_bytes()[0].is_ascii_digit()||t.text.starts_with('.'){
                    let s=t.text.replace('_',"");let v=if s.starts_with("0x")||s.starts_with("0X"){Value::Int(u64::from_str_radix(&s[2..],16).map_err(|_|"hex literal too big")? as i64)}else if let Ok(i)=s.parse::<i64>(){Value::Int(i)}else{Value::Real(s.parse::<f64>().map_err(|_|"invalid numeric literal")?)};Expr::Val(v)
                }else{let mut name=if t.quoted{unquote(&t.text)}else{t.text};if self.eat("("){Expr::Call(name.to_ascii_lowercase(),self.expr_list(")")?)}else{if self.eat("."){name.push('.');name.push_str(&self.ident()?)}Expr::Column(name)}}
            }
        };
        loop{
            let op=self.t.get(self.i).filter(|t|!t.quoted).map(|t|t.text.to_ascii_uppercase()).unwrap_or_default();
            let prec=match op.as_str(){"OR"=>1,"AND"=>2,"="|"=="|"!="|"<>"|"IS"|"IN"|"NOT"=>3,"<"|">"|"<="|">="=>4,"|"|"&"|"<<"|">>"=>5,"+"|"-"=>6,"*"|"/"|"%"=>7,"||"=>8,_=>0};
            if prec==0||prec<min{break}self.i+=1;
            if op=="IN"||op=="NOT"{let neg=op=="NOT";if neg{self.need("IN")?}self.need("(")?;left=Expr::In(Box::new(left),self.expr_list(")")?,neg);continue}
            let op=if op=="IS"&&self.eat("NOT"){String::from("IS NOT")}else{op};
            let right=self.expr(prec+1)?;left=Expr::Binary(op,Box::new(left),Box::new(right));
        }self.depth-=1;Ok(left)
    }
}
