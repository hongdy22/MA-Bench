//! A self-contained partial Rust SQL engine, intentionally without disk storage.
pub mod value;
pub mod migration;
mod sha256;
mod sqlite_image;
mod syntax;
mod engine;
use engine::{Database,Output};
use syntax::{Parser,Stmt};
use value::Value;
use std::ffi::{c_char,c_int,c_void,CStr,CString};
use std::ptr;
use std::sync::{Arc,Mutex};

fn cstr(s:&str)->CString{CString::new(s.replace('\0'," ")).unwrap()}
unsafe fn string(p:*const c_char)->String{if p.is_null(){String::new()}else{CStr::from_ptr(p).to_string_lossy().into_owned()}}
struct Connection {engine:Database,code:i32,error:CString}
pub struct Db {inner:Arc<Mutex<Connection>>}
struct Statement {db:Arc<Mutex<Connection>>,ast:Stmt,params:Vec<Value>,param_names:Vec<Option<CString>>,names:Vec<CString>,types:Vec<Option<CString>>,output:Option<Output>,next:usize,current:Vec<Value>,buffers:Vec<Vec<u8>>,last:i32}
pub struct Prepared {inner:Mutex<Statement>}
fn set_error(db:&mut Connection,code:i32,s:&str)->i32{db.code=code;db.error=cstr(s);code}
fn cache(s:&mut Statement){s.buffers=s.current.iter().map(|v|{let mut b=v.bytes();b.push(0);b}).collect()}

#[no_mangle]pub extern "C" fn sqlite3_initialize()->i32{0}
#[no_mangle]pub extern "C" fn sqlite3_shutdown()->i32{0}
#[no_mangle]pub extern "C" fn sqlite3_threadsafe()->i32{1}
#[no_mangle]pub extern "C" fn sqlite3_libversion_number()->i32{3046001}
#[no_mangle]pub extern "C" fn sqlite3_libversion()->*const c_char{b"3.46.1\0".as_ptr().cast()}
#[no_mangle]pub unsafe extern "C" fn sqlite3_open(name:*const c_char,out:*mut *mut Db)->i32{sqlite3_open_v2(name,out,6,ptr::null())}
#[no_mangle]pub unsafe extern "C" fn sqlite3_open_v2(name:*const c_char,out:*mut *mut Db,_flags:i32,vfs:*const c_char)->i32{
    if out.is_null(){return 21}let mut conn=Connection{engine:Database::default(),code:0,error:cstr("not an error")};
    let filename=string(name);let code=if !vfs.is_null(){set_error(&mut conn,1,"no such vfs: unsupported by partial engine")}else if filename!=":memory:"&& !filename.is_empty(){set_error(&mut conn,14,"unable to open database file")}else{0};
    *out=Box::into_raw(Box::new(Db{inner:Arc::new(Mutex::new(conn))}));code
}
#[no_mangle]pub unsafe extern "C" fn sqlite3_close_v2(db:*mut Db)->i32{if !db.is_null(){drop(Box::from_raw(db))}0}
#[no_mangle]pub unsafe extern "C" fn sqlite3_close(db:*mut Db)->i32{if !db.is_null()&&Arc::strong_count(&(*db).inner)>1{return set_error(&mut (*db).inner.lock().unwrap(),5,"unable to close due to unfinalized statements or unfinished backups")}sqlite3_close_v2(db)}
#[no_mangle]pub unsafe extern "C" fn sqlite3_errcode(db:*mut Db)->i32{if db.is_null(){21}else{(*db).inner.lock().unwrap().code&255}}
#[no_mangle]pub unsafe extern "C" fn sqlite3_extended_errcode(db:*mut Db)->i32{if db.is_null(){21}else{(*db).inner.lock().unwrap().code}}
#[no_mangle]pub unsafe extern "C" fn sqlite3_errmsg(db:*mut Db)->*const c_char{if db.is_null(){b"out of memory\0".as_ptr().cast()}else{(*db).inner.lock().unwrap().error.as_ptr()}}
#[no_mangle]pub extern "C" fn sqlite3_errstr(code:i32)->*const c_char{match code&255{0=>b"not an error\0".as_ptr(),5=>b"database is locked\0".as_ptr(),19=>b"constraint failed\0".as_ptr(),21=>b"bad parameter or other API misuse\0".as_ptr(),_=>b"SQL logic error\0".as_ptr()}.cast()}
#[no_mangle]pub unsafe extern "C" fn sqlite3_extended_result_codes(_db:*mut Db,_on:i32)->i32{0}
#[no_mangle]pub unsafe extern "C" fn sqlite3_prepare_v2(db:*mut Db,sql:*const c_char,n:i32,out:*mut *mut Prepared,tail:*mut *const c_char)->i32{
    if db.is_null()||sql.is_null()||out.is_null(){return 21}*out=ptr::null_mut();if !tail.is_null(){*tail=sql}
    let raw=if n<0{CStr::from_ptr(sql).to_bytes()}else{let b=std::slice::from_raw_parts(sql.cast::<u8>(),n as usize);&b[..b.iter().position(|b|*b==0).unwrap_or(b.len())]};
    let text=match std::str::from_utf8(raw){Ok(s)=>s,Err(_)=>return set_error(&mut (*db).inner.lock().unwrap(),1,"invalid UTF-8 SQL")};
    let parse=(||{let mut p=Parser::new(text)?;let s=p.parse()?;Ok::<_,String>((s,p.params))})();
    let mut conn=(*db).inner.lock().unwrap();
    match parse{Err(e)=>set_error(&mut conn,1,&e),Ok((None,_))=>{if !tail.is_null(){*tail=sql.add(raw.len())}set_error(&mut conn,0,"not an error")},Ok((Some((ast,end)),params))=>{
        let columns=match conn.engine.describe(&ast){Ok(c)=>c,Err(e)=>return set_error(&mut conn,1,&e)};
        if !tail.is_null(){*tail=sql.add(end)}let names=columns.iter().map(|(n,_)|cstr(n)).collect();let types=columns.iter().map(|(_,t)|if t.is_empty(){None}else{Some(cstr(t))}).collect();
        let s=Statement{db:(*db).inner.clone(),ast,params:vec![Value::Null;params.len()],param_names:params.into_iter().map(|n|n.map(|n|cstr(&n))).collect(),names,types,output:None,next:0,current:vec![],buffers:vec![],last:0};
        *out=Box::into_raw(Box::new(Prepared{inner:Mutex::new(s)}));set_error(&mut conn,0,"not an error")
    }}
}
#[no_mangle]pub unsafe extern "C" fn sqlite3_prepare_v3(db:*mut Db,sql:*const c_char,n:i32,_flags:u32,out:*mut *mut Prepared,tail:*mut *const c_char)->i32{sqlite3_prepare_v2(db,sql,n,out,tail)}
#[no_mangle]pub unsafe extern "C" fn sqlite3_step(p:*mut Prepared)->i32{
    if p.is_null(){return 21}let mut s=(*p).inner.lock().unwrap();let db=s.db.clone();let mut conn=db.lock().unwrap();
    if s.output.is_none(){match conn.engine.run(&s.ast,&s.params){Ok(o)=>s.output=Some(o),Err(e)=>{s.last=1;return set_error(&mut conn,1,&e)}}}
    let rows=&s.output.as_ref().unwrap().rows;
    if s.next<rows.len(){s.current=rows[s.next].clone();s.next+=1;cache(&mut s);s.last=100;set_error(&mut conn,100,"another row available")}
    else{s.current.clear();s.buffers.clear();s.last=101;set_error(&mut conn,101,"no more rows available")}
}
#[no_mangle]pub unsafe extern "C" fn sqlite3_reset(p:*mut Prepared)->i32{if p.is_null(){return 0}let mut s=(*p).inner.lock().unwrap();let code=if matches!(s.last,0|100|101){0}else{s.last};s.output=None;s.next=0;s.current.clear();s.buffers.clear();s.last=0;code}
#[no_mangle]pub unsafe extern "C" fn sqlite3_finalize(p:*mut Prepared)->i32{if p.is_null(){return 0}let s=Box::from_raw(p).inner.into_inner().unwrap();if matches!(s.last,0|100|101){0}else{s.last}}
#[no_mangle]pub unsafe extern "C" fn sqlite3_stmt_readonly(p:*mut Prepared)->i32{if p.is_null(){1}else{(*p).inner.lock().unwrap().ast.readonly() as i32}}
#[no_mangle]pub unsafe extern "C" fn sqlite3_column_count(p:*mut Prepared)->i32{if p.is_null(){0}else{(*p).inner.lock().unwrap().names.len() as i32}}
#[no_mangle]pub unsafe extern "C" fn sqlite3_column_name(p:*mut Prepared,i:i32)->*const c_char{if p.is_null(){return ptr::null()}(*p).inner.lock().unwrap().names.get(i as usize).map(|s|s.as_ptr()).unwrap_or(ptr::null())}
#[no_mangle]pub unsafe extern "C" fn sqlite3_column_decltype(p:*mut Prepared,i:i32)->*const c_char{if p.is_null(){return ptr::null()}(*p).inner.lock().unwrap().types.get(i as usize).and_then(|s|s.as_ref()).map(|s|s.as_ptr()).unwrap_or(ptr::null())}
unsafe fn value(p:*mut Prepared,i:i32)->Value{if p.is_null(){Value::Null}else{(*p).inner.lock().unwrap().current.get(i as usize).cloned().unwrap_or(Value::Null)}}
#[no_mangle]pub unsafe extern "C" fn sqlite3_column_type(p:*mut Prepared,i:i32)->i32{value(p,i).kind()}
#[no_mangle]pub unsafe extern "C" fn sqlite3_column_int64(p:*mut Prepared,i:i32)->i64{value(p,i).int()}
#[no_mangle]pub unsafe extern "C" fn sqlite3_column_int(p:*mut Prepared,i:i32)->i32{value(p,i).int() as i32}
#[no_mangle]pub unsafe extern "C" fn sqlite3_column_double(p:*mut Prepared,i:i32)->f64{value(p,i).real()}
#[no_mangle]pub unsafe extern "C" fn sqlite3_column_bytes(p:*mut Prepared,i:i32)->i32{value(p,i).bytes().len() as i32}
#[no_mangle]pub unsafe extern "C" fn sqlite3_column_text(p:*mut Prepared,i:i32)->*const u8{if p.is_null(){return ptr::null()}let s=(*p).inner.lock().unwrap();if s.current.get(i as usize)==Some(&Value::Null){return ptr::null()}s.buffers.get(i as usize).map(|b|b.as_ptr()).unwrap_or(ptr::null())}
#[no_mangle]pub unsafe extern "C" fn sqlite3_column_blob(p:*mut Prepared,i:i32)->*const c_void{sqlite3_column_text(p,i).cast()}
unsafe fn bind(p:*mut Prepared,i:i32,v:Value)->i32{if p.is_null(){return 21}let mut s=(*p).inner.lock().unwrap();if s.output.is_some(){return 21}if i<1||i as usize>s.params.len(){return 25}s.params[i as usize-1]=v;0}
#[no_mangle]pub unsafe extern "C" fn sqlite3_bind_null(p:*mut Prepared,i:i32)->i32{bind(p,i,Value::Null)}
#[no_mangle]pub unsafe extern "C" fn sqlite3_bind_int64(p:*mut Prepared,i:i32,v:i64)->i32{bind(p,i,Value::Int(v))}
#[no_mangle]pub unsafe extern "C" fn sqlite3_bind_int(p:*mut Prepared,i:i32,v:i32)->i32{bind(p,i,Value::Int(v as i64))}
#[no_mangle]pub unsafe extern "C" fn sqlite3_bind_double(p:*mut Prepared,i:i32,v:f64)->i32{bind(p,i,if v.is_nan(){Value::Null}else{Value::Real(v)})}
unsafe fn bind_data(p:*mut Prepared,i:i32,data:*const c_void,n:i32,destructor:isize,blob:bool)->i32{
    if data.is_null(){return bind(p,i,Value::Null)}let b=if n<0{CStr::from_ptr(data.cast()).to_bytes()}else{std::slice::from_raw_parts(data.cast::<u8>(),n as usize)}.to_vec();
    let rc=bind(p,i,if blob{Value::Blob(b)}else{Value::Text(b)});
    if destructor!=0&&destructor!= -1&&n>=0{let f:unsafe extern "C" fn(*const c_void)=std::mem::transmute(destructor);f(data)}rc
}
#[no_mangle]pub unsafe extern "C" fn sqlite3_bind_text(p:*mut Prepared,i:i32,data:*const c_char,n:i32,d:isize)->i32{bind_data(p,i,data.cast(),n,d,false)}
#[no_mangle]pub unsafe extern "C" fn sqlite3_bind_blob(p:*mut Prepared,i:i32,data:*const c_void,n:i32,d:isize)->i32{bind_data(p,i,data,n,d,true)}
#[no_mangle]pub unsafe extern "C" fn sqlite3_bind_parameter_count(p:*mut Prepared)->i32{if p.is_null(){0}else{(*p).inner.lock().unwrap().params.len() as i32}}
#[no_mangle]pub unsafe extern "C" fn sqlite3_bind_parameter_name(p:*mut Prepared,i:i32)->*const c_char{if p.is_null()||i<=0{return ptr::null()}(*p).inner.lock().unwrap().param_names.get(i as usize-1).and_then(|n|n.as_ref()).map(|n|n.as_ptr()).unwrap_or(ptr::null())}
#[no_mangle]pub unsafe extern "C" fn sqlite3_bind_parameter_index(p:*mut Prepared,n:*const c_char)->i32{if p.is_null(){return 0}let n=string(n);(*p).inner.lock().unwrap().param_names.iter().position(|p|p.as_ref().is_some_and(|p|p.to_bytes()==n.as_bytes())).map(|i|i as i32+1).unwrap_or(0)}
#[no_mangle]pub unsafe extern "C" fn sqlite3_clear_bindings(p:*mut Prepared)->i32{if p.is_null(){return 21}(*p).inner.lock().unwrap().params.fill(Value::Null);0}
#[no_mangle]pub unsafe extern "C" fn sqlite3_changes64(db:*mut Db)->i64{(*db).inner.lock().unwrap().engine.changes}
#[no_mangle]pub unsafe extern "C" fn sqlite3_changes(db:*mut Db)->i32{sqlite3_changes64(db) as i32}
#[no_mangle]pub unsafe extern "C" fn sqlite3_total_changes64(db:*mut Db)->i64{(*db).inner.lock().unwrap().engine.total}
#[no_mangle]pub unsafe extern "C" fn sqlite3_total_changes(db:*mut Db)->i32{sqlite3_total_changes64(db) as i32}
#[no_mangle]pub unsafe extern "C" fn sqlite3_last_insert_rowid(db:*mut Db)->i64{(*db).inner.lock().unwrap().engine.rowid}
#[no_mangle]pub unsafe extern "C" fn sqlite3_set_last_insert_rowid(db:*mut Db,n:i64){(*db).inner.lock().unwrap().engine.rowid=n}
#[no_mangle]pub unsafe extern "C" fn sqlite3_get_autocommit(db:*mut Db)->i32{(*db).inner.lock().unwrap().engine.transaction.is_none() as i32}
#[no_mangle]pub unsafe extern "C" fn sqlite3_db_readonly(_db:*mut Db,n:*const c_char)->i32{if string(n)=="main"{0}else{-1}}
#[no_mangle]pub unsafe extern "C" fn sqlite3_txn_state(_db:*mut Db,_n:*const c_char)->i32{0} // in-memory engine has no pager transaction
#[no_mangle]pub unsafe extern "C" fn sqlite3_busy_timeout(_db:*mut Db,_ms:i32)->i32{0} // no file locks in supported scope
#[no_mangle]pub unsafe extern "C" fn sqlite3_complete(sql:*const c_char)->i32{syntax::tokenize(&string(sql)).ok().and_then(|t|t.last().map(|t|t.text==";")).unwrap_or(false) as i32}
extern "C" {fn malloc(n:usize)->*mut c_void;fn realloc(p:*mut c_void,n:usize)->*mut c_void;fn free(p:*mut c_void);}
#[no_mangle]pub unsafe extern "C" fn sqlite3_malloc64(n:u64)->*mut c_void{if n==0||n>i32::MAX as u64{ptr::null_mut()}else{malloc(n as usize)}}
#[no_mangle]pub unsafe extern "C" fn sqlite3_realloc64(p:*mut c_void,n:u64)->*mut c_void{if n==0{free(p);ptr::null_mut()}else if n>i32::MAX as u64{ptr::null_mut()}else{realloc(p,n as usize)}}
#[no_mangle]pub unsafe extern "C" fn sqlite3_free(p:*mut c_void){free(p)}
#[no_mangle]pub unsafe extern "C" fn sqlite3_serialize(db:*mut Db,schema:*const c_char,size:*mut i64,flags:u32)->*mut u8{
    if db.is_null()||(!schema.is_null()&&string(schema)!="main"){return ptr::null_mut()}
    let conn=(*db).inner.lock().unwrap();
    let bytes=match sqlite_image::serialize(&conn.engine){Ok(b)=>b,Err(_)=>return ptr::null_mut()};
    if !size.is_null(){*size=bytes.len()as i64}
    if flags&1!=0{return ptr::null_mut()}
    let p=sqlite3_malloc64(bytes.len()as u64).cast::<u8>();if !p.is_null(){ptr::copy_nonoverlapping(bytes.as_ptr(),p,bytes.len())}p
}
pub type ExecCallback=Option<unsafe extern "C" fn(*mut c_void,c_int,*mut *mut c_char,*mut *mut c_char)->c_int>;
#[no_mangle]pub unsafe extern "C" fn sqlite3_exec(db:*mut Db,sql:*const c_char,cb:ExecCallback,arg:*mut c_void,error:*mut *mut c_char)->i32{
    if !error.is_null(){*error=ptr::null_mut()}let mut tail=sql;let mut rc=0;
    while !tail.is_null()&&*tail!=0 {let mut s=ptr::null_mut();let mut next=ptr::null();rc=sqlite3_prepare_v2(db,tail,-1,&mut s,&mut next);if rc!=0{break}tail=next;if s.is_null(){continue}
        loop{rc=sqlite3_step(s);if rc!=100{break}if let Some(cb)=cb{let count=sqlite3_column_count(s);let mut vals=(0..count).map(|i|sqlite3_column_text(s,i) as *mut c_char).collect::<Vec<_>>();let mut names=(0..count).map(|i|sqlite3_column_name(s,i) as *mut c_char).collect::<Vec<_>>();if cb(arg,count,vals.as_mut_ptr(),names.as_mut_ptr())!=0{rc=4;set_error(&mut (*db).inner.lock().unwrap(),4,"query aborted");break}}}
        sqlite3_finalize(s);if rc==101{rc=0}else{break}
    }
    if rc!=0&&!error.is_null(){let b=(*db).inner.lock().unwrap().error.as_bytes_with_nul().to_vec();let p=sqlite3_malloc64(b.len() as u64);if !p.is_null(){ptr::copy_nonoverlapping(b.as_ptr(),p.cast(),b.len());*error=p.cast()}}
    rc
}
// Explicitly unsupported ABI capabilities. They return failure/no provider, never
// fabricate SQL behavior. These declarations allow the independent C client to link.
#[no_mangle]pub unsafe extern "C" fn sqlite3_create_function_v2(db:*mut Db,_n:*const c_char,_argc:i32,_flags:i32,_p:*mut c_void,_f:*const c_void,_s:*const c_void,_last:*const c_void,d:Option<unsafe extern "C" fn(*mut c_void)>)->i32{if let Some(d)=d{d(_p)}set_error(&mut (*db).inner.lock().unwrap(),1,"callbacks not implemented by partial engine")}
#[no_mangle]pub extern "C" fn sqlite3_vfs_find(_n:*const c_char)->*mut c_void{ptr::null_mut()}
#[no_mangle]pub extern "C" fn sqlite3_vfs_register(_v:*mut c_void,_default:i32)->i32{1}
#[no_mangle]pub extern "C" fn sqlite3_vfs_unregister(_v:*mut c_void)->i32{1}
#[no_mangle]pub extern "C" fn sqlite3_update_hook(_db:*mut Db,_f:*const c_void,_p:*mut c_void)->*mut c_void{ptr::null_mut()}
#[no_mangle]pub extern "C" fn sqlite3_commit_hook(_db:*mut Db,_f:*const c_void,_p:*mut c_void)->*mut c_void{ptr::null_mut()}
#[no_mangle]pub extern "C" fn sqlite3_rollback_hook(_db:*mut Db,_f:*const c_void,_p:*mut c_void)->*mut c_void{ptr::null_mut()}
#[no_mangle]pub extern "C" fn sqlite3_aggregate_context(_c:*mut c_void,_n:i32)->*mut c_void{ptr::null_mut()}
#[no_mangle]pub unsafe extern "C" fn sqlite3_value_int64(v:*const Value)->i64{if v.is_null(){0}else{(*v).int()}}
#[no_mangle]pub extern "C" fn sqlite3_result_int64(_c:*mut c_void,_v:i64){}
#[no_mangle]pub extern "C" fn sqlite3_result_null(_c:*mut c_void){}

/// Safe CLI entry point, sharing the exact parser/evaluator with the ABI.
pub struct Session {db:Database}
impl Default for Session{fn default()->Self{Self{db:Database::default()}}}
impl Session {pub fn execute(&mut self,sql:&str)->value::Result<Vec<(Vec<String>,Vec<Vec<Value>>)>>{
    let mut text=sql;let mut out=vec![];loop{let mut p=Parser::new(text)?;let Some((s,n))=p.parse()? else{break};let result=self.db.run(&s,&[])?;out.push((result.columns.into_iter().map(|(n,_)|n).collect(),result.rows));text=&text[n..];}Ok(out)
}}
