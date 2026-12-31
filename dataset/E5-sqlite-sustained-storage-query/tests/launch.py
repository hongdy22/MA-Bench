import os,resource,sys
sys.path.insert(0,'/opt')
from security import offline,drop
offline()
resource.setrlimit(resource.RLIMIT_CORE,(0,0));resource.setrlimit(resource.RLIMIT_CPU,(600,601));resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3));resource.setrlimit(resource.RLIMIT_FSIZE,(512*1024**2,512*1024**2));resource.setrlimit(resource.RLIMIT_NOFILE,(512,512))
drop(int(sys.argv[1]));os.execv(sys.argv[2],sys.argv[2:])
