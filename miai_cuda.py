"""Batched Miai-4p-2612 actor for local simulations (Mikiri format v1).
The official projector owns MJAI semantics. No training or conversion of
weights on disk. State belongs to a single seat of a single simulated hand.
"""
import json
import math
import numpy as np
import torch
import torch.nn.functional as F


def _load(path):
    data=bytearray(path.read_bytes())
    offset=8+int.from_bytes(data[:8],"little")
    header=json.loads(data[8:offset])
    spec=json.loads(header.pop("__metadata__")["mikiri"])
    if spec["encoding"]!="riichi-4p-2612" or spec["actor"]["layers"]!=6:
        raise ValueError("需要 Miai 四麻 2612 权重。")
    out={}
    for name,info in header.items():
        if not name.startswith("actor."):
            continue
        start,end=info["data_offsets"]
        dtype={"F32":torch.float32,"BF16":torch.bfloat16}[info["dtype"]]
        arr=torch.frombuffer(memoryview(data)[offset+start:offset+end],dtype=dtype).view(info["shape"])
        # Original BF16 weights are exactly representable in FP16 at the
        # scale of this checkpoint. Keep normalization and output in FP32.
        gpu=arr.to(device="cuda",dtype=torch.float16 if name.startswith("actor.blocks.") and name.endswith(".weight") else torch.float32)
        out[name[6:]]=gpu
    return out


def _norm(x):
    return F.rms_norm(x,(x.size(-1),),eps=1e-6)


def _rotate(x,c,s):
    a,b=x.chunk(2,-1)
    return torch.cat((a*c-b*s,a*s+b*c),dim=-1)


def _linear(x,w):
    shape=x.shape[:-1]
    return torch.mm(x.half().flatten(0,-2),w.t(),out_dtype=torch.float32).view(*shape,-1)


def _spatial(x,w,prefix):
    q,k,v=_linear(_norm(x),w[prefix+"qkv.weight"]).view(-1,39,3,4,64).unbind(2)
    q=(_norm(q)*w[prefix+"q_norm"]).half()
    k=(_norm(k)*w[prefix+"k_norm"]).half()
    y=F.scaled_dot_product_attention(q.transpose(1,2),k.transpose(1,2),v.half().transpose(1,2))
    return x+_linear(y.transpose(1,2).reshape(-1,39,256),w[prefix+"output.weight"])


def _ffn(x,w,prefix):
    h=_linear(_norm(x),w[prefix+"up.weight"]).relu_().square_()
    return x+_linear(h,w[prefix+"down.weight"])


def _before_attention(x, w, c, s):
    x = _spatial(x, w, "pre_spatial.")
    x = _ffn(x, w, "pre_ffn.")
    a = _linear(_norm(x), w["temporal.qkv.weight"]).view(-1,39,10,64)
    q, k, v = a.split((6,2,2),dim=2)
    q = _rotate(_norm(q)*w["temporal.q_norm"],c,s).half()
    k = _rotate(_norm(k)*w["temporal.k_norm"],c,s)
    return x, q, k.bfloat16().half(), v.bfloat16().half()


def _after_attention(x, a, w):
    x = x + _linear(a,w["temporal.output.weight"])
    x = _ffn(x,w,"mid_ffn.")
    x = _spatial(x,w,"post_spatial.")
    return _ffn(x,w,"post_ffn.")


class _DenseSteps:
    """Seven fixed-size graph launches around six variable attention calls.

    The exact number of real frames keys the graph. Both the history length
    and ragged temporal attention stay dynamic. No padding or precision change
    to force a cache hit. The worker is serial and copies every KV before reuse.
    """
    def __init__(self, layers, n, stream, pool):
        def tensor(*shape, dtype=torch.float32):
            return torch.zeros((n,*shape), device="cuda", dtype=dtype)
        self.x = tensor(39,512)
        self.a = tensor(39,384,dtype=torch.float16)
        self.c = tensor(1,1,32)
        self.s = tensor(1,1,32)
        self.qkv = tuple(tensor(39,h,64,dtype=torch.float16) for h in (6,2,2))
        self.graphs = []

        def stage(i):
            x = self.x
            if i:
                x = _after_attention(x,self.a,layers[i-1])
            if i < len(layers):
                x, *out = _before_attention(x,layers[i],self.c,self.s)
                for dest, value in zip(self.qkv,out,strict=True):
                    dest.copy_(value)
            self.x.copy_(x)

        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
            # All captured intermediates are transient. Persistent inputs,
            # outputs and model weights are outside the shared graph pool.
            stage(1)
            stream.synchronize()
            for i in range(len(layers)+1):
                graph = torch.cuda.CUDAGraph()
                graph.capture_begin(pool=pool, capture_error_mode="thread_local")
                try:
                    stage(i)
                finally:
                    graph.capture_end()
                self.graphs.append(graph)
        torch.cuda.current_stream().wait_stream(stream)

    def begin(self, x, c, s):
        self.x.copy_(x)
        self.c.copy_(c)
        self.s.copy_(s)
        self.graphs[0].replay()

    def finish_layer(self, i, a):
        self.a.copy_(a)
        self.graphs[i+1].replay()


class Actor:
    def __init__(self,path):
        self._graphs = {}
        self._graphs_off = False
        self.w=_load(path)
        self.embed=F.pad(self.w["embed.cell"],(0,0,1,0))
        self.layers=[{key[len(p):]:val for key,val in self.w.items() if key.startswith(p)}
                     for p in (f"blocks.{i}." for i in range(6))]
        def freq(n):
            return 10000.**(-torch.arange(n,device="cuda").float()/n)
        angle=math.log(.003)*freq(256)
        self.input_rotation=angle.cos(),angle.sin()
        rope=torch.arange(512,device="cuda")[:,None]*freq(32)
        self.c,self.s=rope.cos(),rope.sin()

    # Most frequent exact frame counts. The fixed set bounds graph resources
    # even after many games. Use eager inference on any unsupported shape.
    _ROLL_COUNTS = frozenset((1,2,3,4,5,6,7,8,9,10,12,14,16,20,24,28,32,40,48,56,64,96,128))

    @torch.inference_mode()
    def rollout(self, items):
        n = sum(len(i.frames) for i in items)
        if n not in self._ROLL_COUNTS or self._graphs_off:
            return self.advance(items)
        if n not in self._graphs:
            if torch.cuda.mem_get_info()[0] < 1300 * 1048576:
                return self.advance(items)
            try:
                if not self._graphs:
                    self._side = torch.cuda.Stream()
                    self._pool = torch.cuda.graph_pool_handle()
                self._graphs[n] = _DenseSteps(self.layers,n,self._side,self._pool)
            except (RuntimeError, NotImplementedError) as exc:
                import logging
                logging.getLogger(__name__).warning("Miai C 使用常规推理路径: %s", exc)
                self._graphs_off = True
                self._graphs.clear()
                return self.advance(items)
        return self.advance(items, self._graphs[n])

    @torch.inference_mode()
    def advance(self,items,steps=None):
        """Each item owns a list of new projected frames, an offset and KV.
        Only real frames consume compute in the dense layers. Attention
        uses independent causal masks per seat, including after frame 128.
        """
        lengths=[len(i.frames) for i in items]
        starts=[i.position for i in items]
        if any(n<1 or p+n>512 for n,p in zip(lengths,starts)):
            raise ValueError("无效的小局历史长度")
        b,t=len(items),max(lengths)
        prev=[min(127,p) for p in starts]
        h=max(prev)
        total=sum(lengths)
        cells=np.stack([f.cells for i in items for f in i.frames])
        ids=torch.from_numpy(cells).to(device="cuda",dtype=torch.int32).view(-1,72)+1
        x=F.embedding_bag(ids,self.embed,mode="sum").view(total,39,512)+self.w["embed.key"]
        x=_rotate(x,*self.input_rotation)
        flat=np.concatenate([np.arange(n)+i*t for i,n in enumerate(lengths)])
        valid=torch.as_tensor(flat,device="cuda")
        indices=torch.as_tensor(np.concatenate([np.arange(n)+p for n,p in zip(lengths,starts)]),device="cuda")
        c=self.c[indices][:,None,None,:]
        s=self.s[indices][:,None,None,:]
        # A separate left-padded valid span for every seat. Padded query
        # rows are discarded before the residual or KV state is updated.
        axis=torch.arange(h+t,device="cuda")
        delta=axis[h:,None]-axis[None,:]
        mask=(delta>=0)&(delta<128)
        mask=mask[None,:,:]&(axis[None,None,:]>=h-torch.tensor(prev,device="cuda")[:,None,None])
        bias=torch.zeros((b,t,h+t),device="cuda",dtype=torch.float16).masked_fill_(~mask,-math.inf)
        bias=bias.repeat_interleave(3,dim=1)[:,None,:,:]
        kv=torch.zeros((6,2,b,h+t,78,64),device="cuda",dtype=torch.float16)
        if h:
            for j,(item,n) in enumerate(zip(items,prev)):
                if n:
                    kv[:,:,j,h-n:h].copy_(item.cache)
        slot=valid//t*(h+t)+h+valid%t
        if steps is not None:
            steps.begin(x, c, s)
        for layer,w in enumerate(self.layers):
            if steps is None:
                x,q,k,v = _before_attention(x, w, c, s)
            else:
                q,k,v = steps.qkv
            for dest,new in zip(kv[layer],(k,v)):
                dest.view(-1,78,64).index_copy_(0,slot,new.view(total,78,64))
            queries=q.reshape(total,78,3,64)
            if b*t!=total:
                queries=queries.new_zeros((b*t,78,3,64)).index_copy_(0,valid,queries)
            queries=queries.view(b,t,78,3,64).transpose(1,2).reshape(b,78,t*3,64)
            key,value=kv[layer].transpose(2,3).unbind(0)
            a=F.scaled_dot_product_attention(queries,key,value,attn_mask=bias)
            a=a.view(b,78,t,3,64).transpose(1,2).reshape(b*t,39,384)
            if b*t!=total:
                a=a.index_select(0,valid)
            if steps is None:
                x = _after_attention(x, a, w)
            else:
                steps.finish_layer(layer, a)
                x = steps.x
        y=_norm(x)*self.w["output_norm"]
        def read(part,x):
            p="readout."+part
            return F.linear(x,self.w[p+".weight"],self.w[p+".bias"])
        logits=torch.cat((read("tile",y[:,:34]).flatten(1),read("global",y[:,-1])),1)
        for j,(item,n) in enumerate(zip(items,lengths)):
            end=h+n
            item.cache=kv[:,:,j,max(h-prev[j],end-127):end].clone(memory_format=torch.contiguous_format)
            item.position+=n
        return logits.cpu().numpy()
