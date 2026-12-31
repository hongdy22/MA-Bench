#[repr(C)]pub struct Mixed{n:u64,x:f64}
#[no_mangle]pub extern "C" fn rust_callback(a:u64,b:f64,c:u64,d:f64,e:u64,f:f64,g:u64,h:f64,i:u64,j:f64,k:u64,l:f64,m:u64,n:f64,o:u64,p:f64,q:u64,r:f64)->Mixed{
    Mixed{n:a+c+e+g+i+k+m+o+q,x:b+d+f+h+j+l+n+p+r}
}
