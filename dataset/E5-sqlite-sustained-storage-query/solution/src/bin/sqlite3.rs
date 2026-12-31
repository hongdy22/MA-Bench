//! Basic batch shell for the partial engine; no external processes or engines.
use sqlite3::{Session,value::Value};
use std::io::{self,Read};
fn quoted(s:&str)->String{format!("\"{}\"",s.replace('"',"\"\""))}
fn main(){
    let mut mode=String::from("list");let mut headers=false;let mut null=String::new();let mut separator=String::from("|");
    let mut args=std::env::args().skip(1);let mut positional=vec![];
    while let Some(a)=args.next(){match a.as_str(){"-batch"=>{},"-init"=>{args.next();},"-header"=>headers=true,"-csv"=>mode="csv".into(),"-separator"=>separator=args.next().unwrap_or("|".into()),_=>positional.push(a)}}
    if positional.first().is_some_and(|p|p!=":memory:"){eprintln!("Error: partial engine supports only :memory:");std::process::exit(1)}
    let input=if positional.len()>1{positional[1..].join(" ")}else{let mut s=String::new();io::stdin().read_to_string(&mut s).unwrap();s};
    let mut session=Session::default();let mut sql=String::new();let mut failed=false;
    for line in input.lines().chain(std::iter::once("")){
        if line.starts_with('.')&&sql.trim().is_empty(){let mut parts=line.splitn(2,' ');let command=parts.next().unwrap();let arg=parts.next().unwrap_or("").trim();match command{
            ".mode"=>mode=arg.into(),".headers"=>headers=arg=="on",".nullvalue"=>null=arg.into(),".separator"=>separator=arg.into(),
            _=>{eprintln!("Error: unsupported command {command}");failed=true}
        }continue}
        sql.push_str(line);sql.push('\n');if !sql.contains(';')&&!line.is_empty(){continue}
        if sql.trim().is_empty(){continue}
        match session.execute(&sql){Ok(outputs)=>for (names,rows) in outputs{if rows.is_empty(){continue}let sep=if mode=="tabs"{"\t"}else if mode=="csv"{","}else{&separator};
            if headers&&matches!(mode.as_str(),"list"|"tabs"|"csv"){println!("{}",names.join(sep))}
            for row in rows{let fields=row.iter().map(|v|{let s=if *v==Value::Null{null.clone()}else{v.string()};if mode=="csv"&&(s.contains([',','"','\n','\r'])||s.is_empty()&&*v!=Value::Null){quoted(&s)}else{s}}).collect::<Vec<_>>();
                match mode.as_str(){"list"|"tabs"|"csv"=>println!("{}",fields.join(sep)),"line"=>{for (n,v) in names.iter().zip(fields){println!("{n} = {v}")}println!()},_=>{eprintln!("Error: unsupported output mode {mode}");failed=true}}
            }
        },Err(e)=>{eprintln!("Error: {e}");failed=true}}
        sql.clear();
    }
    if failed{std::process::exit(1)}
}
