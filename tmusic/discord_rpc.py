"""Discord IPC transport supporting concurrent official Discord and Vesktop clients."""
import json
import os
from pathlib import Path
import socket
import struct
import uuid


def sockets():
    root=Path(os.environ.get('XDG_RUNTIME_DIR',f'/run/user/{os.getuid()}'))
    paths=[]
    for base in (root,Path('/tmp')):
        for pattern in ('discord-ipc-*','app/*/discord-ipc-*','snap.discord/discord-ipc-*','vesktop/discord-ipc-*'):
            for path in base.glob(pattern):
                try:
                    if path.is_socket() and path.stat().st_uid==os.getuid(): paths.append(str(path))
                except OSError: pass
    return sorted(set(paths))


class Connection:
    def __init__(self,path,client_id):
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.socket.settimeout(1)
        try:
            self.socket.connect(path)
            self.send(0,{'v':1,'client_id':client_id})
            data=self.receive()
            if data.get('evt')!='READY': raise RuntimeError('Discord rejected the application ID')
        except Exception:
            self.socket.close()
            raise

    def send(self,opcode,payload):
        data=json.dumps(payload).encode()
        self.socket.sendall(struct.pack('<II',opcode,len(data))+data)

    def read(self,length):
        data=b''
        while len(data)<length:
            chunk=self.socket.recv(length-len(data))
            if not chunk: raise ConnectionError('Discord closed the socket')
            data+=chunk
        return data

    def receive(self):
        for _ in range(20):
            opcode,length=struct.unpack('<II',self.read(8))
            if length>1_000_000: raise ValueError('Discord reply too large')
            data=self.read(length)
            if opcode==3:
                self.socket.sendall(struct.pack('<II',4,length)+data)
                continue
            if opcode==2: raise ConnectionError('Discord disconnected')
            value=json.loads(data)
            if value.get('evt')=='ERROR':
                code=(value.get('data') or {}).get('code','unknown')
                raise RuntimeError(f'Discord rejected the request (code {code})')
            return value
        raise RuntimeError('Too many Discord messages')

    def update(self,activity):
        nonce=uuid.uuid4().hex
        self.send(1,{'cmd':'SET_ACTIVITY','args':{'pid':os.getpid(),'activity':activity},'nonce':nonce})
        for _ in range(20):
            reply=self.receive()
            if reply.get('nonce')==nonce:
                if activity is not None and not isinstance(reply.get('data'),dict):
                    raise RuntimeError('Discord acknowledged the request without an activity')
                return reply.get('data')
        raise RuntimeError('Discord did not acknowledge activity')

    def close(self): self.socket.close()
