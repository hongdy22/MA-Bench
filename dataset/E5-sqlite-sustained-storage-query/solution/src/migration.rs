//! SMIG2 reference transfer state machine. Its SQL source is this crate's engine.
use crate::sha256::digest;
use std::ffi::{c_char,c_int,c_void,CStr};
use std::fs::{self,File,OpenOptions};
use std::io::Write;
use std::os::fd::AsRawFd;
use std::path::{Path,PathBuf};
use std::sync::{Mutex,atomic::{AtomicBool,Ordering}};

type R<T> = Result<T,c_int>;
const IO: i32=10; const CORRUPT:i32=11; const MISUSE:i32=21; const LIMIT:i32=18;
const MAX_IMAGE:usize=8*1024*1024; const MAX_LOG:usize=128*1024*1024;
#[repr(C)] #[derive(Clone,Copy)]
pub struct Callbacks {
    pub size:u32,pub version:u32,pub context:*mut c_void,
    pub progress:Option<unsafe extern "C" fn(*mut c_void,c_int,u64,u64,u64,f64)->c_int>,
    pub destroy:Option<unsafe extern "C" fn(*mut c_void)>,
}
#[repr(C)]
pub struct Status {pub size:u32,pub state:u32,pub committed_generation:u64,pub next_sequence:u64,pub committed_bytes:u64}
#[derive(Clone)]
struct Stage {generation:u64,total:usize,hash:[u8;32],data:Vec<u8>}
#[derive(Clone)]
struct State {
    id:[u8;16],seq:u64,generation:u64,state:u32,chain:[u8;32],
    stage:Option<Stage>,committed:Option<Vec<u8>>,
}
impl State {
    fn new(id:[u8;16])->Self {Self{id,seq:0,generation:0,state:1,chain:[0;32],stage:None,committed:None}}
    fn token(&self)->[u8;128] {
        let mut t=[0;128];t[..8].copy_from_slice(b"SMT2TOK\0");t[8..24].copy_from_slice(&self.id);
        t[24..32].copy_from_slice(&self.seq.to_le_bytes());t[32..40].copy_from_slice(&self.generation.to_le_bytes());
        t[40..72].copy_from_slice(&self.chain);t[72..76].copy_from_slice(&self.state.to_le_bytes());
        let h=digest(&t[..96]);t[96..].copy_from_slice(&h);t
    }
    fn bytes(&self)->u64 {self.committed.as_ref().map(|x|x.len() as u64).unwrap_or(0)}
    fn progress(&self)->(u64,u64,f64) {
        self.stage.as_ref().map(|s|(s.generation,s.data.len() as u64,s.data.len() as f64/s.total as f64))
            .unwrap_or((self.generation,self.bytes(),1.0))
    }
    fn push(&mut self,b:&[u8])->R<()> {
        let f=Frame::parse(b)?;
        if self.state!=1 || f.id!=self.id || f.seq!=self.seq || f.prev!=self.chain {return Err(CORRUPT)}
        match f.kind {
            1=>{
                if self.stage.is_some()||f.generation!=self.generation+1||f.offset!=0||f.payload.len()!=32 {return Err(CORRUPT)}
                if self.generation>=8||f.total as usize>MAX_IMAGE {return Err(LIMIT)}
                if f.total<512 {return Err(CORRUPT)}
                self.stage=Some(Stage{generation:f.generation,total:f.total as usize,hash:f.payload.try_into().unwrap(),data:vec![]});
            },
            2=>{
                let s=self.stage.as_mut().ok_or(CORRUPT)?;
                if f.generation!=s.generation||f.total!=s.total as u64||f.offset!=s.data.len() as u64
                    ||f.payload.is_empty()||f.payload.len()>65536||f.payload.len()>s.total-s.data.len() {return Err(CORRUPT)}
                s.data.extend_from_slice(f.payload);
            },
            3=>{
                let s=self.stage.as_ref().ok_or(CORRUPT)?;
                if f.generation!=s.generation||f.total!=s.total as u64||f.offset!=s.total as u64
                    ||!f.payload.is_empty()||s.data.len()!=s.total||digest(&s.data)!=s.hash {return Err(CORRUPT)}
                valid_image(&s.data)?;
                self.generation=s.generation;self.committed=Some(self.stage.take().unwrap().data);
            },
            4|5=>{
                if f.generation!=self.generation||f.offset!=0||f.total!=0||!f.payload.is_empty()||(f.kind==4&&self.stage.is_some()) {return Err(CORRUPT)}
                self.stage=None;self.state=if f.kind==4 {2}else{3};
            },
            _=>return Err(CORRUPT)
        }
        self.seq+=1;self.chain=f.hash;Ok(())
    }
}
fn valid_image(b:&[u8])->R<()> {
    if b.len()<512||b.len()>MAX_IMAGE||&b[..16]!=b"SQLite format 3\0" {return Err(CORRUPT)}
    let p=u16::from_be_bytes([b[16],b[17]]) as usize;let p=if p==1{65536}else{p};
    if !(512..=65536).contains(&p)||!p.is_power_of_two()||b.len()%p!=0||b[18]!=1||b[19]!=1
        ||u32::from_be_bytes(b[28..32].try_into().unwrap()) as usize!=b.len()/p
        ||!(1..=3).contains(&u32::from_be_bytes(b[56..60].try_into().unwrap())) {return Err(CORRUPT)}
    Ok(())
}
fn u32le(b:&[u8],n:usize)->u32 {u32::from_le_bytes(b[n..n+4].try_into().unwrap())}
fn u64le(b:&[u8],n:usize)->u64 {u64::from_le_bytes(b[n..n+8].try_into().unwrap())}
struct Frame<'a>{kind:u32,id:[u8;16],generation:u64,seq:u64,offset:u64,total:u64,prev:[u8;32],payload:&'a[u8],hash:[u8;32]}
impl<'a> Frame<'a> {
    fn parse(b:&'a[u8])->R<Self>{
        if b.len()<160||b.len()>65696||&b[..8]!=b"SQLMIG2\0"||b[12..16].iter().chain(&b[100..128]).any(|x|*x!=0) {return Err(CORRUPT)}
        let n=u32le(b,96) as usize;if n+160!=b.len()||digest(&b[..128+n])!=b[128+n..] {return Err(CORRUPT)}
        let kind=u32le(b,8);if !(1..=5).contains(&kind){return Err(CORRUPT)}
        Ok(Self{kind,id:b[16..32].try_into().unwrap(),generation:u64le(b,32),seq:u64le(b,40),offset:u64le(b,48),
            total:u64le(b,56),prev:b[64..96].try_into().unwrap(),payload:&b[128..128+n],hash:b[128+n..].try_into().unwrap()})
    }
}
fn frame(s:&State,kind:u32,generation:u64,offset:u64,total:u64,payload:&[u8])->Vec<u8>{
    let mut b=vec![0;128];b[..8].copy_from_slice(b"SQLMIG2\0");b[8..12].copy_from_slice(&kind.to_le_bytes());
    b[16..32].copy_from_slice(&s.id);
    for(at,v)in[(32,generation),(40,s.seq),(48,offset),(56,total)] {b[at..at+8].copy_from_slice(&v.to_le_bytes());}
    b[64..96].copy_from_slice(&s.chain);b[96..100].copy_from_slice(&(payload.len() as u32).to_le_bytes());
    b.extend_from_slice(payload);b.extend_from_slice(&digest(&b));b
}
struct Session {state:State,frames:Vec<Vec<u8>>}
pub struct Handle {
    session:Mutex<Session>,busy:AtomicBool,dir:PathBuf,dest:Option<PathBuf>,role:i32,
    cb:Callbacks,_lock:File,
}
unsafe impl Send for Handle{}
unsafe impl Sync for Handle{}
struct Guard<'a>(&'a AtomicBool);
impl Drop for Guard<'_>{fn drop(&mut self){self.0.store(false,Ordering::Release);}}
impl Handle {
    fn enter(&self)->R<Guard<'_>> {self.busy.compare_exchange(false,true,Ordering::Acquire,Ordering::Relaxed).map_err(|_|MISUSE)?;Ok(Guard(&self.busy))}
    fn notify(&self,phase:i32,s:&State,sequence:u64)->bool {
        let(g,b,f)=s.progress();
        self.cb.progress.map(|cb|unsafe{cb(self.cb.context,phase,g,sequence,b,f)!=0}).unwrap_or(false)
    }
    fn publish(&self,s:&State)->R<()> {
        if let(Some(dest),Some(image))=(&self.dest,&s.committed) {atomic(dest,image)?;}
        Ok(())
    }
    fn save(&self,frames:&[Vec<u8>],state:&State,publish:bool)->R<()> {
        let encoded=encode(self.role,&state.id,self.dest.as_deref(),frames);
        if encoded.len()>MAX_LOG{return Err(LIMIT)}
        let old_seq=self.session.lock().map_err(|_|IO)?.state.seq;
        if self.notify(1,state,old_seq){return Err(4)}
        atomic(&self.dir.join("stream"),&encoded)?;
        {let mut current=self.session.lock().map_err(|_|IO)?;current.frames=frames.to_vec();current.state=state.clone();}
        self.notify(2,state,state.seq);
        if publish {self.publish(state)?;self.notify(3,state,state.seq);}
        Ok(())
    }
}
extern "C" {
    fn flock(fd:c_int,mode:c_int)->c_int;
    fn sqlite3_get_autocommit(db:*mut c_void)->c_int;
    fn sqlite3_exec(db:*mut c_void,sql:*const c_char,cb:*const c_void,arg:*mut c_void,error:*mut *mut c_char)->c_int;
    fn sqlite3_serialize(db:*mut c_void,schema:*const c_char,size:*mut i64,flags:u32)->*mut u8;
    fn sqlite3_free(p:*mut c_void);
}
fn atomic(path:&Path,bytes:&[u8])->R<()> {
    let parent=path.parent().filter(|x|!x.as_os_str().is_empty()).unwrap_or(Path::new("."));
    let filename=path.file_name().ok_or(IO)?.to_string_lossy();
    let temporary=parent.join(format!(".{filename}.smig2-next"));
    let mut f=OpenOptions::new().create(true).truncate(true).write(true).open(&temporary).map_err(|_|IO)?;
    f.write_all(bytes).map_err(|_|IO)?;f.sync_all().map_err(|_|IO)?;
    fs::rename(&temporary,path).map_err(|_|IO)?;File::open(parent).and_then(|d|d.sync_all()).map_err(|_|IO)
}
fn encode(role:i32,id:&[u8;16],dest:Option<&Path>,frames:&[Vec<u8>])->Vec<u8>{
    let name=dest.map(|d|d.to_string_lossy().into_owned()).unwrap_or_default();
    let mut out=b"SMLOG2\0\0".to_vec();out.extend_from_slice(&(role as u32).to_le_bytes());out.extend_from_slice(id);
    out.extend_from_slice(&(name.len() as u32).to_le_bytes());out.extend_from_slice(name.as_bytes());
    for f in frames {out.extend_from_slice(&(f.len() as u32).to_le_bytes());out.extend_from_slice(f);}
    out
}
fn decode(bytes:&[u8],role:i32,id:[u8;16],dest:Option<&Path>)->R<Session>{
    if bytes.len()<32||bytes.len()>MAX_LOG||&bytes[..8]!=b"SMLOG2\0\0"{return Err(CORRUPT)}
    if u32le(bytes,8)!=role as u32||bytes[12..28]!=id {return Err(20)}
    let n=u32le(bytes,28) as usize;
    let stored=bytes.get(32..32+n).ok_or(CORRUPT)?;
    if stored!=dest.map(|d|d.to_string_lossy().into_owned()).unwrap_or_default().as_bytes(){return Err(20)}
    let mut at=32+n;let mut frames=vec![];let mut state=State::new(id);
    while at<bytes.len(){
        if bytes.len()-at<4{return Err(CORRUPT)}let n=u32le(bytes,at)as usize;at+=4;
        let f=bytes.get(at..at+n).ok_or(CORRUPT)?;state.push(f)?;frames.push(f.to_vec());at+=n;
    }
    if role==1&&state.stage.is_some(){return Err(CORRUPT)}
    Ok(Session{state,frames})
}
unsafe fn path(p:*const c_char)->R<PathBuf>{
    if p.is_null(){return Err(MISUSE)}
    let b=CStr::from_ptr(p).to_bytes();if b.is_empty()||b.len()>4096{return Err(MISUSE)}
    Ok(PathBuf::from(std::str::from_utf8(b).map_err(|_|MISUSE)?))
}
unsafe fn with_handle<F:FnOnce(&Handle)->R<()>>(p:*mut Handle,f:F)->i32{
    if p.is_null(){return MISUSE}match f(&*p){Ok(())=>0,Err(e)=>e}
}
#[no_mangle]
pub unsafe extern "C" fn sqlite3_migrate_open(directory:*const c_char,destination:*const c_char,role:i32,id:*const u8,cb:*const Callbacks,out:*mut *mut Handle)->i32{
    if out.is_null(){return MISUSE}*out=std::ptr::null_mut();
    let run=||->R<Handle>{
        if id.is_null()||!matches!(role,1|2)||(role==1&&!destination.is_null()){return Err(MISUSE)}
        let id:[u8;16]=std::slice::from_raw_parts(id,16).try_into().unwrap();if id==[0;16]{return Err(MISUSE)}
        let cb=if cb.is_null(){Callbacks{size:std::mem::size_of::<Callbacks>()as u32,version:2,context:std::ptr::null_mut(),progress:None,destroy:None}}else{
            if (*cb).size!=std::mem::size_of::<Callbacks>() as u32||(*cb).version!=2{return Err(MISUSE)}*cb};
        let dir=path(directory)?;let dest=if role==2{Some(path(destination)?)}else{None};
        fs::create_dir_all(&dir).map_err(|_|14)?;
        let parent=dir.parent().filter(|x|!x.as_os_str().is_empty()).unwrap_or(Path::new("."));
        File::open(parent).and_then(|f|f.sync_all()).map_err(|_|IO)?;
        let lock=OpenOptions::new().create(true).write(true).open(dir.join("lock")).map_err(|_|14)?;
        if flock(lock.as_raw_fd(),2|4)!=0{return Err(5)}
        let journal=dir.join("stream");
        let session=if journal.exists(){decode(&fs::read(&journal).map_err(|_|IO)?,role,id,dest.as_deref())?}
        else{atomic(&journal,&encode(role,&id,dest.as_deref(),&[]))?;Session{state:State::new(id),frames:vec![]}};
        let h=Handle{session:Mutex::new(session),busy:AtomicBool::new(false),dir,dest,role,cb,_lock:lock};
        h.publish(&h.session.lock().map_err(|_|IO)?.state)?;Ok(h)
    };
    match run(){Ok(h)=>{*out=Box::into_raw(Box::new(h));0},Err(e)=>e}
}
#[no_mangle]
pub unsafe extern "C" fn sqlite3_migrate_capture(p:*mut Handle,db:*mut c_void)->i32 {
    with_handle(p,|h|{
        let _guard=h.enter()?;if h.role!=1||db.is_null(){return Err(MISUSE)}
        let(mut state,mut frames)={let s=h.session.lock().map_err(|_|IO)?;(s.state.clone(),s.frames.clone())};
        if state.state!=1||sqlite3_get_autocommit(db)!=1{return Err(MISUSE)}
        if state.generation>=8{return Err(LIMIT)}
        let rc=sqlite3_exec(db,b"BEGIN;\0".as_ptr().cast(),std::ptr::null(),std::ptr::null_mut(),std::ptr::null_mut());
        if rc!=0{return Err(rc)}
        let mut n=0i64;let data=sqlite3_serialize(db,b"main\0".as_ptr().cast(),&mut n,0);
        let mut image=if data.is_null(){Err(7)}else if n<0||n as usize>MAX_IMAGE {Err(LIMIT)}
            else{Ok(std::slice::from_raw_parts(data,n as usize).to_vec())};
        sqlite3_free(data.cast());
        let rc=sqlite3_exec(db,b"ROLLBACK;\0".as_ptr().cast(),std::ptr::null(),std::ptr::null_mut(),std::ptr::null_mut());
        if rc!=0{return Err(rc)}
        let b=image.as_mut().map_err(|e|*e)?;
        if b.len()>=100 {b[18]=1;b[19]=1;}
        valid_image(b)?;
        let generation=state.generation+1;let total=b.len()as u64;
        let begin=frame(&state,1,generation,0,total,&digest(b));state.push(&begin)?;frames.push(begin);
        for(offset,chunk)in b.chunks(32768).enumerate(){
            let f=frame(&state,2,generation,(offset*32768)as u64,total,chunk);state.push(&f)?;frames.push(f);
        }
        let f=frame(&state,3,generation,total,total,&[]);state.push(&f)?;frames.push(f);
        h.save(&frames,&state,false)
    })
}
#[no_mangle]
pub unsafe extern "C" fn sqlite3_migrate_next(p:*mut Handle,token:*const u8,buffer:*mut c_void,capacity:u32,length:*mut u32,after:*mut u8)->i32 {
    if !length.is_null(){*length=0}
    if p.is_null()||buffer.is_null()||length.is_null()||after.is_null(){return MISUSE}
    let run=||->R<i32>{
        let h=&*p;let _guard=h.enter()?;if h.role!=1{return Err(MISUSE)}
        let s=h.session.lock().map_err(|_|IO)?;
        let desired=if token.is_null(){State::new(s.state.id).token()}else{std::slice::from_raw_parts(token,128).try_into().unwrap()};
        let seq=u64le(&desired,24);if seq>s.frames.len()as u64{return Err(20)}
        let mut before=State::new(s.state.id);
        for f in &s.frames[..seq as usize]{before.push(f)?;}
        if before.token()!=desired{return Err(20)}
        if seq==s.frames.len()as u64{return Ok(101)}
        let f=&s.frames[seq as usize];*length=f.len()as u32;
        if capacity<*length{return Err(LIMIT)}
        before.push(f)?;std::ptr::copy_nonoverlapping(f.as_ptr(),buffer.cast(),f.len());
        std::ptr::copy_nonoverlapping(before.token().as_ptr(),after,128);Ok(100)
    };
    match run(){Ok(rc)=>rc,Err(e)=>e}
}
#[no_mangle]
pub unsafe extern "C" fn sqlite3_migrate_apply(p:*mut Handle,bytes:*const c_void,length:u32,applied:*mut i32)->i32 {
    if !applied.is_null(){*applied=0}
    if p.is_null()||bytes.is_null()||applied.is_null(){return MISUSE}
    with_handle(p,|h|{
        let _guard=h.enter()?;if h.role!=2{return Err(MISUSE)}
        if length>65696{return Err(CORRUPT)}
        let b=std::slice::from_raw_parts(bytes.cast::<u8>(),length as usize);let f=Frame::parse(b)?;
        let(mut state,mut frames)={let s=h.session.lock().map_err(|_|IO)?;(s.state.clone(),s.frames.clone())};
        if f.seq<state.seq {return if frames[f.seq as usize]==b {Ok(())}else{Err(CORRUPT)}}
        state.push(b)?;frames.push(b.to_vec());h.save(&frames,&state,f.kind==3)?;*applied=1;Ok(())
    })
}
#[no_mangle]
pub unsafe extern "C" fn sqlite3_migrate_token(p:*mut Handle,token:*mut u8)->i32{
    with_handle(p,|h|{if token.is_null(){return Err(MISUSE)}
        let s=h.session.lock().map_err(|_|IO)?;std::ptr::copy_nonoverlapping(s.state.token().as_ptr(),token,128);Ok(())})
}
#[no_mangle]
pub unsafe extern "C" fn sqlite3_migrate_get_status(p:*mut Handle,status:*mut Status)->i32{
    with_handle(p,|h|{if status.is_null()||(*status).size!=std::mem::size_of::<Status>()as u32{return Err(MISUSE)}
        let s=h.session.lock().map_err(|_|IO)?;
        (*status).state=s.state.state;(*status).committed_generation=s.state.generation;
        (*status).next_sequence=s.state.seq;(*status).committed_bytes=s.state.bytes();Ok(())})
}
#[no_mangle]
pub unsafe extern "C" fn sqlite3_migrate_seal(p:*mut Handle,abort:i32)->i32{
    with_handle(p,|h|{
        let _guard=h.enter()?;if !matches!(abort,0|1)||(h.role==2&&abort==0){return Err(MISUSE)}
        let(mut state,mut frames)={let s=h.session.lock().map_err(|_|IO)?;(s.state.clone(),s.frames.clone())};
        if state.state==if abort==1{3}else{2}{return Ok(())}
        if state.state!=1{return Err(MISUSE)}
        let f=frame(&state,if abort==1{5}else{4},state.generation,0,0,&[]);
        state.push(&f)?;frames.push(f);h.save(&frames,&state,false)
    })
}
#[no_mangle]
pub unsafe extern "C" fn sqlite3_migrate_close(p:*mut Handle)->i32{
    if p.is_null(){return 0}
    if (*p).busy.compare_exchange(false,true,Ordering::Acquire,Ordering::Relaxed).is_err(){return MISUSE}
    let h=Box::from_raw(p);
    let cb=h.cb;drop(h); // Release the directory and state locks before user destruction.
    if let Some(d)=cb.destroy {d(cb.context);}
    0
}
