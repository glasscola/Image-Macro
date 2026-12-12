"""Image Macro: portable project model, image matching and cancellable runner."""
import base64, copy, io, json, math, threading, time, uuid
from pathlib import Path
import numpy as np
from PIL import Image
from imacro_flow import Workflow, Jump, validate_flow
from automation_errors import CaptureError, PointerMoved, TargetUnavailable, WindowMissing
from error_report import public_message, report
from macro_tabs import tab_count, tab_steps, validate_tabs
from contextlib import ExitStack, nullcontext
from desktop import MOUSE_BUTTON_LABELS

KINDS = {'image':'이미지 작업','text':'글자 입력','scroll':'스크롤','hold':'키 누르고 있기','wait':'이미지 기다리기', 'find':'이미지 찾기', 'click':'찾은 위치 클릭',
 'point':'좌표 클릭', 'drag':'드래그', 'key':'키 입력', 'delay':'시간 대기',
 'loop':'반복 그룹', 'condition':'이미지 조건', 'break':'이 반복 탈출',
 'continue':'다음 반복', 'stop':'전체 정지', 'record':'녹화 동작',
 'value_set':'값 바꾸기', 'value_if':'값 조건'}

VALUE_OPS = {'set':'정하기','add':'더하기'}
VALUE_TESTS = {'>=':'이상','<=':'이하','==':'같음','!=':'다름','>':'초과','<':'미만'}
SCHEDULE_KINDS = ('daily','every','open')

def value_holds(value, test, amount):
    return {'>=':value>=amount,'<=':value<=amount,'==':value==amount,
            '!=':value!=amount,'>':value>amount,'<':value<amount}[test]

def validate_schedules(p):
    items=p.get('schedules',[])
    if not isinstance(items,list) or len(items)>20: raise ValueError('예약 설정 오류')
    for item in items:
        if not isinstance(item,dict) or item.get('kind') not in SCHEDULE_KINDS: raise ValueError('예약 설정 오류')
        if type(item.get('enabled',True)) is not bool: raise ValueError('예약 설정 오류')
        if item['kind']=='daily':
            at=item.get('time')
            if not isinstance(at,str) or len(at)!=5 or at[2]!=':' or not (at[:2]+at[3:]).isdigit() \
                    or int(at[:2])>23 or int(at[3:])>59:
                raise ValueError('예약 시각 오류')
        if item['kind']=='every':
            minutes=item.get('minutes')
            if type(minutes) is not int or not 1<=minutes<=1440: raise ValueError('예약 간격 오류')

HEAVY_EVERY=2.0
# Saver: a waiting step whose screen has not changed (outside spots that
# always change, see stillness.py) for SAVER_AFTER seconds checks every
# SAVER_INTERVAL and runs the background search at most every SAVER_RECOVERY.
SAVER=True
SAVER_AFTER=3.0
SAVER_INTERVAL=.12
SAVER_RECOVERY=1.0
SAVER_HEAVY=8.0
SAVER_FULL=2.0     # while saving, a full search still runs at least this often
STILL_EVERY=.25
DIRTY_TILES=True
DIRTY_BYTES=60*1024*1024
UI_TARGETS=True

def step(kind):
    return dict(id=uuid.uuid4().hex, kind=kind, name=KINDS[kind], enabled=True,
      image='', threshold=.9, timeout=10., stable=1, scales=[.8,.9,1.,1.1,1.2],
      roi=None, offset=[.5,.5], source='', seconds=1., count=10, x=0,y=0,
      x2=200,y2=200,key='enter', failure='stop', children=[], otherwise=[],
      events=[], watch='', watch_timing='during',watch_apply='action',watch_action='break',
      image_mode='wait',image_action='click',button='left',clicks=1,interval=.1,text='',scroll=3,
      color_match=True, window=None, window_scope=False, alternates=[], anchor=None,
      monitor=None, roi_rel=None, scope_auto=False, uia=None, context=None,
      var='횟수', op='add', amount=1, test='>=')

def encode_image(im):
    buf=io.BytesIO(); im.convert('RGB').save(buf,format='PNG')
    return base64.b64encode(buf.getvalue()).decode('ascii')

MAX_IMAGE_TEXT=48*1024*1024
MAX_PROJECT_BYTES=512*1024*1024
BACKUPS=3

def image_size(data):
    """(width, height) read from the image header, before any pixels are
    decoded: a shared project cannot make the app unpack a huge image."""
    if not isinstance(data,str) or len(data)>MAX_IMAGE_TEXT:
        raise ValueError('이미지 크기 오류')
    try:
        with Image.open(io.BytesIO(base64.b64decode(data,validate=True))) as im:
            return im.size
    except Exception as error:
        raise ValueError('이미지를 읽을 수 없습니다.') from error

def decode_image(data):
    return Image.open(io.BytesIO(base64.b64decode(data,validate=True))).convert('RGB')

def project(): return dict(format='ImageMacro',version=1,images={},steps=[])

def repeat_waits_for_image(step, continuous):
    return (step['kind'] in ('image','wait') and step['failure']=='stop'
            and not step['otherwise'] and (continuous or step.get('repeat_while_visible',False)))

def step_images(s):
    """Every image a step refers to: its target, watch image, other looks,
    landmark and saved surroundings."""
    found={s.get('image'),s.get('watch'),*s.get('alternates',[])}
    for key in ('anchor','context'):
        if isinstance(s.get(key),dict):
            found.add(s[key].get('image'))
    found.discard('');found.discard(None)
    return found

def walk(steps):
    for s in steps:
        yield s
        yield from walk(s['children']); yield from walk(s['otherwise'])

def validate(p,ready=True,*,on_legacy_motion=None):
    if p.get('format')!='ImageMacro' or p.get('version')!=1: raise ValueError('지원하지 않는 프로젝트 형식입니다.')
    validate_tabs(p)
    if type(p.get('keep_learned',False)) is not bool:
        raise ValueError('찾은 모양 저장 설정 오류')
    if type(p.get('repeat_on_reappear',False)) is not bool:
        raise ValueError('첫 이미지 재등장 설정 오류')
    count=p.get('workflow_repeats',1)
    if type(count) is not int or not 0<=count<=100000:
        raise ValueError('전체 반복 횟수 오류')
    ids=set()
    converted=0
    def number(v,lo,hi):
        if not isinstance(v,(int,float)) or not math.isfinite(v) or not lo<=v<=hi: raise ValueError('숫자 설정 범위 오류')
    def visit(items,depth=0,loops=0):
        nonlocal converted
        if depth>24: raise ValueError('중첩이 너무 깊습니다 (최대 24).')
        if not isinstance(items,list): raise ValueError('단계 목록 오류')
        for s in items:
            for key,value in step(s['kind']).items():s.setdefault(key,value)
            if s['kind'] not in KINDS or s['id'] in ids: raise ValueError('단계 종류 또는 ID 오류')
            ids.add(s['id'])
            if len(ids)>10000: raise ValueError('단계가 너무 많습니다.')
            if 'wait_forever' in s and type(s['wait_forever']) is not bool:
                raise ValueError('기다림 설정 오류')
            if type(s.get('advance_on_next',False)) is not bool:
                raise ValueError('다음 이미지 이동 설정 오류')
            repeat=s.get('repeat_while_visible',False)
            if type(repeat) is not bool or (repeat and s['kind']!='image'):
                raise ValueError('이미지 반복 설정 오류')
            if ready and repeat and s['enabled'] and not any(child.get('enabled',True) for child in s['children']) and s.get('image_action')!='click':
                raise ValueError('구간 반복을 켠 이미지에 실행할 행동을 추가하세요.')
            # Legacy recordings already store a representative image in 'image'.
            moving=s.pop('moving',False)
            variants=s.pop('variants',[])
            s.pop('motion_feature',None)
            converted+=int(bool(moving or variants))
            number(s.get('before',0),0,3600)
            number(s['threshold'],.01,1); number(s['timeout'],.1,3600)
            number(s['stable'],1,100); number(s['seconds'],0,3600); number(s['count'],1,100000)
            if int(s['count'])!=s['count'] or int(s['stable'])!=s['stable']: raise ValueError('횟수는 정수입니다.')
            if not s['scales'] or len(s['scales'])>25: raise ValueError('배율 설정 오류')
            for v in s['scales']: number(v,.2,4)
            if s['failure'] not in ('stop','skip'): raise ValueError('실패 처리 오류')
            if s['watch_timing'] not in ('during','after') or s['watch_apply'] not in ('action','group') or s['watch_action'] not in ('break','continue','stop'): raise ValueError('감시 설정 오류')
            if s.get('roi') is not None:
                if len(s['roi'])!=4: raise ValueError('영역 형식 오류')
                x,y,w,h=s['roi']; number(w,2,30000); number(h,2,30000)
            if len(s['offset'])!=2: raise ValueError('클릭 위치 오류')
            for v in s['offset']: number(v,0,1)
            if s['image_mode'] not in ('wait','once') or s['image_action'] not in ('click','actions'):raise ValueError('이미지 동작 설정 오류')
            if not isinstance(s.get('color_match',True),bool): raise ValueError('색 일치 설정 오류')
            window=s.get('window')
            if window is not None and (not isinstance(window,dict) or
                                       not all(isinstance(window.get(k,''),str) for k in ('title','cls','exe'))):
                raise ValueError('창 설정 오류')
            if not isinstance(s.get('window_scope',False),bool): raise ValueError('창 설정 오류')
            if s.get('monitor') is not None and (not isinstance(s['monitor'],str) or len(s['monitor'])>64):
                raise ValueError('모니터 설정 오류')
            if not isinstance(s.get('scope_auto',False),bool): raise ValueError('범위 설정 오류')
            control=s.get('uia')
            if control is not None:
                if (not isinstance(control,dict) or type(control.get('type')) is not int
                        or not all(isinstance(control.get(k,''),str) for k in ('name','aid'))
                        or not isinstance(control.get('frac'),list) or len(control['frac'])!=4):
                    raise ValueError('화면 구성 정보 오류')
                for v in control['frac']: number(v,-100,100)
                if 'index' in control:
                    if (type(control['index']) is not int or type(control.get('count')) is not int
                            or not 0<=control['index']<control['count']<=40
                            or not isinstance(control.get('parent',''),str) or len(control.get('parent',''))>80):
                        raise ValueError('화면 구성 정보 오류')
                if not isinstance(control.get('web',False),bool): raise ValueError('화면 구성 정보 오류')
            if s.get('roi_rel') is not None:
                if not isinstance(s['roi_rel'],list) or len(s['roi_rel'])!=4: raise ValueError('영역 형식 오류')
                for v in s['roi_rel'][:2]: number(v,-30000,30000)
                for v in s['roi_rel'][2:]: number(v,2,30000)
            alternates=s.get('alternates',[])
            if not isinstance(alternates,list) or len(alternates)>8 or not all(isinstance(a,str) for a in alternates):
                raise ValueError('다른 모양 설정 오류')
            if any(a not in p['images'] for a in alternates): raise ValueError('다른 모양 이미지 누락')
            for anchor in (s.get('context'),):
                if anchor is not None and (not isinstance(anchor,dict) or anchor.get('image') not in p['images']):
                    raise ValueError('주변 정보 설정 오류')
                if anchor is not None:
                    number(anchor.get('dx',0),-30000,30000); number(anchor.get('dy',0),-30000,30000)
            anchor=s.get('anchor')
            if anchor is not None:
                if not isinstance(anchor,dict) or anchor.get('image') not in p['images']:
                    raise ValueError('기준점 설정 오류')
                number(anchor.get('dx',0),-30000,30000); number(anchor.get('dy',0),-30000,30000)
            if s['button'] not in MOUSE_BUTTON_LABELS:raise ValueError('마우스 버튼 오류')
            if (not isinstance(s['var'],str) or not 1<=len(s['var'].strip())<=40 or s['op'] not in VALUE_OPS
                    or s['test'] not in VALUE_TESTS or type(s['amount']) is not int or abs(s['amount'])>10**9):
                raise ValueError('값 설정 오류')
            number(s['clicks'],1,100);number(s['interval'],0,60)
            if ready and s['kind'] in ('image','wait','find','condition') and s['enabled'] and s['image'] not in p['images']: raise ValueError(s['name']+': 이미지를 선택하세요.')
            if ready and s['kind']=='click' and not s['source']: raise ValueError('클릭할 인식 단계를 연결하세요.')
            if s['watch'] and s['watch'] not in p['images']: raise ValueError('감시 이미지 누락')
            if s['kind'] in ('break','continue') and not loops: raise ValueError('반복 밖에 탈출/다음 반복 단계가 있습니다.')
            visit(s['children'],depth+1,loops+(s['kind']=='loop')); visit(s['otherwise'],depth+1,loops)
    validate_schedules(p)
    all_steps = [stage for index in range(tab_count(p)) for stage in tab_steps(p,index)]
    for index in range(tab_count(p)):
        visit(tab_steps(p,index))
    sizes = {}
    for uid,asset in p['images'].items():
        asset.pop('motion_mask',None)
        number(asset.get('dpi',96),48,768)
        size=image_size(asset.get('data'))
        if min(size)<4 or max(size)>8000: raise ValueError('이미지 크기 오류')
        decode_image(asset['data'])
        sizes[uid] = size
    # v1/v2 assigned the template crop itself as a search region. Keep a backup
    # and repair only that exact legacy signature; explicit user scopes survive.
    for s in walk(all_steps):
        if s['roi'] and not s.get('scope_explicit') and s['image'] in p['images']:
            size=sizes[s['image']]
            if tuple(s['roi'][2:])==size:
                s['legacy_capture_roi']=s['roi'];s['roi']=None
    validate_flow(p)
    if converted and on_legacy_motion is not None:
        on_legacy_motion(converted)
    return p

def backups(path):
    """Earlier saved versions of a project, newest first."""
    path=Path(path)
    return [b for b in (path.with_name(f'{path.name}.bak{i}') for i in range(1,BACKUPS+1)) if b.is_file()]

def save(p,path):
    """Write atomically and keep the previous BACKUPS versions as
    <name>.bak1 (newest) ... <name>.bak3."""
    validate(p,ready=False); path=Path(path); temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(p,ensure_ascii=False,indent=2),encoding='utf-8')
    if path.is_file():
        try:
            for i in range(BACKUPS,1,-1):
                older=path.with_name(f'{path.name}.bak{i-1}')
                if older.is_file():
                    older.replace(path.with_name(f'{path.name}.bak{i}'))
            import shutil
            shutil.copy2(path,path.with_name(f'{path.name}.bak1'))
        except OSError:
            pass  # a backup that cannot be written never blocks saving
    temp.replace(path)

def load(path,*,on_legacy_motion=None):
    path=Path(path)
    if path.stat().st_size>MAX_PROJECT_BYTES:
        raise ValueError('프로젝트 파일이 너무 큽니다.')
    p=validate(json.loads(path.read_text(encoding='utf-8')),ready=False,
               on_legacy_motion=on_legacy_motion)
    for index in range(tab_count(p)):
        for s in walk(tab_steps(p,index)):
            if s['kind']=='image' and s['image_mode']=='wait' and s['timeout']==10:
                s.setdefault('wait_forever',True)
    return p

def expand_image_clicks(project):
    steps = [stage for index in range(tab_count(project)) for stage in tab_steps(project,index)]
    for image in walk(steps):
        if image['kind']=='image' and image['image_action']=='click':
            action=step('click')
            action.update(source=image['id'], configured_target=True, image_retry=True)
            for field in ('offset','button','clicks','interval'):
                action[field]=copy.deepcopy(image[field])
            image['children'].insert(0,action)
            image['image_action']='actions'


from recognition import match, search_regions, Model, recheck, _full_box


def scoped(s):
    return (s['roi'] is not None or bool(s.get('window_scope') and s.get('window'))
            or bool(s.get('monitor')))


def public_failure(status):
    """What the release build tells the user. Internal recognition reasons
    (color, glyph, candidate counts, similarity) stay out of the interface."""
    if status=='capture_error':
        return '화면을 읽을 수 없습니다'
    return '이미지를 찾지 못했습니다'

class Halt(Exception): pass
class InputTargetChanged(Exception): pass
class Flow(Exception):
    def __init__(self,action,owner=None): self.action=action; self.owner=owner

class ImageLeft(Exception):
    def __init__(self, image_id):
        self.image_id=image_id


class Runner(Workflow):
    capture_error = CaptureError
    def __init__(self,p,emit,capture=None,output=None,*,editor_at=None,
                 shared_capture=None,input_gate=None,validated=False):
        self.p=copy.deepcopy(p if validated else validate(p)); self.emit=emit
        from desktop import capture_runtime
        self.native_capture=capture is None
        self.capture_source=capture or capture_runtime
        self.runtime_capture=None
        self.shared_capture=shared_capture
        self.input_gate=input_gate
        self.visible_repeat_depth=0
        self.output=output; self.cancel=threading.Event(); self.paused=threading.Event()
        self.editor_at=editor_at
        self.results={}; self.watches=[]; self.last_watch=0; self.held_keys=set(); self.paused_time=0
        self.probe_cache=threading.local()
        self.recovery_thread=None
        self.heavy_at={}
        self.still_since={}
        self.learned_images={}
        self.learned={}
        self.pressed=[]
        self.values={}
        self.layout=None
        self.ui_finder=None
        self.scope_override=set()
        self.scope_notes=set()
        self.wide_at={}
        self.last_frame=None
        self.route_frame = None
        self.continuous=self.p.get('workflow_repeats',1)==0
        self.templates={k:Model(decode_image(v['data'])) for k,v in p['images'].items()}
        self.init_flow()
        if self.native_capture and not self.output:
            from desktop import Input
            self.input=Input()
        self.has_legacy_live_watch=any(s['kind']=='loop' and s['watch'] and s['watch_timing']=='during'
                                       for s in walk(self.p['steps']))

    def capture(self,roi):
        try:
            return self.capture_source(roi)
        except Exception as error:
            raise CaptureError(str(error)) from error

    def probe(self,s,image=None,*,shared_frame=None,diagnostic=True,budget=1,quick=False,
              checkpoint=None,runtime_capture=None,heavy=True):
        """Search for the step's image; with alternates (other looks of the same
        target) and an anchor (a landmark the target sits next to)."""
        options=dict(diagnostic=diagnostic,budget=budget,quick=quick,checkpoint=checkpoint,
                     runtime_capture=runtime_capture,heavy=heavy)
        if image is None and s.get('uia') and s.get('window'):
            r=self.probe_control(s,diagnostic)
            if r is not None:
                return r
        if image is None and s.get('anchor'):
            return self.probe_near_anchor(s,shared_frame,options)
        r=self.probe_one(s,image,shared_frame=shared_frame,**options)
        if image is None and r.get('status')=='ambiguous' and s.get('context'):
            # Look-alikes: the surroundings saved at registration pick one.
            near=self.probe_near_anchor(dict(s,anchor=s['context']),shared_frame,options)
            if near['found']:
                return near
            return r
        if image is None and not r['found'] and r.get('status')!='ambiguous':
            other=self.probe_other_monitors(s,options)
            if other is not None:
                return other
        if image is not None or r['found'] or r.get('status')=='ambiguous' or not s.get('alternates'):
            return r
        frame,used,_=self.probe_cache.frame
        for other in s['alternates']:
            if other not in self.templates:
                continue
            alt=self.probe_one(s,other,exact_frame=(frame,used),**options)
            if alt['found'] or alt.get('status')=='ambiguous':
                return dict(alt,image=other)
        return r

    def probe_control(self,s,diagnostic=True):
        """The target found through the program's own description of its
        controls (see ui_target), or None to use the image search."""
        if not UI_TARGETS or not self.native_capture:
            return None
        from ui_target import Finder
        from window_scope import window_handle
        from search_scope import contains
        try:
            hwnd=window_handle(s['window'])
            if not hwnd:
                return None
            if self.ui_finder is None:
                self.ui_finder=Finder()
            box=self.ui_finder.find(s['id'],s['uia'],hwnd)
            if box is None:
                return None
            from desktop import bounds
            dx,dy,dw,dh=bounds()
            x,y,w,h=box
            if x<dx or y<dy or x+w>dx+dw or y+h>dy+dh or not contains(self.area(s),box):
                return None
            template=self.templates[s['image']]
            if s.get('color_match',True):
                from recognition import color_mismatch
                pixels=np.asarray(self.capture(box))
                if pixels.shape[:2]!=(h,w) or color_mismatch(pixels,template,(0,0,w,h)):
                    return None
        except (CaptureError,WindowMissing):
            return None
        px=x+min(w-1,round(w*s['offset'][0])); py=y+min(h-1,round(h*s['offset'][1]))
        r=dict(found=True,status='found',reason='발견',score=1.,scale=w/template.width,second=0,
               box=box,point=(px,py),method='uia')
        if diagnostic:
            self.last_detection=r
        return r

    def probe_other_monitors(self,s,options):
        """A step that searches the monitor it was captured on (chosen
        automatically) also looks at every monitor now and then, at most
        every HEAVY_EVERY seconds: the window may have been moved. Once found
        there, the step searches every monitor for the rest of the run."""
        if (not s.get('scope_auto') or not s.get('monitor') or s['id'] in self.scope_override
                or s.get('roi') is not None or (s.get('window_scope') and s.get('window'))):
            return None
        now=time.monotonic()
        if now-self.wide_at.get(s['id'],-1e9)<HEAVY_EVERY:
            return None
        self.wide_at[s['id']]=now
        wide=dict(s,monitor=None,scope_auto=False)
        r=self.probe_one(wide,None,**dict(options,quick=True,budget=1))
        if not r['found']:
            return None
        self.scope_override.add(s['id'])
        self.emit('log',f'{s["name"]} · 다른 모니터에서 찾음 · 이번 실행은 전체 화면에서 찾습니다')
        return r

    def learn(self,s,r):
        """Remember how the target actually looks on this screen when it was
        found by a slower, tolerant path (another size, the label's text...).
        Later searches in this run compare those pixels exactly first.
        Kept in memory; the editor adds them to the step as other looks only
        when the project's '찾은 모양 저장' option is on."""
        method=r.get('method')
        if not self.native_capture or s.get('anchor') or not r.get('box'):
            return
        if method in ('exact_rgb','learned','uia') or (method is None and abs(r.get('scale',1)-1)<.03):
            return
        try:
            model=self.templates[r.get('image') or s['image']]
            x,y,w,h=_full_box(r,model) if method=='silhouette' else r['box']
            if w<6 or h<6 or w>4000 or h>4000:
                return
            image=self.capture((x,y,w,h))
            if image.size!=(w,h):
                return
        except Exception:
            return
        seen=self.learned.setdefault(s['id'],[])
        key=f'learned:{s["id"]}:{len(seen)}'
        self.learned_images[key]=(s['id'],image,r.get('dpi',96))
        if len(self.learned_images)>64:
            self.learned_images.pop(next(iter(self.learned_images)))
        self.templates[key]=Model(image)
        self.p['images'][key]=dict(name='learned',dpi=r.get('dpi',96))
        seen.append(key)
        del seen[:-3]

    def probe_learned(self,s,frame,origin,cancel):
        from recognition_multiscale import exact_anchors
        pixels=None
        for key in reversed(self.learned.get(s['id'],[])):
            model=self.templates[key]
            if pixels is None:
                pixels=np.asarray(frame)
            hits,_=exact_anchors(pixels,model,cancel,2,maximum=8000,candidate_limit=24)
            if len(hits)>1:
                return dict(found=False,status='ambiguous',reason='후보 여러 개',box=None,point=None,score=1.)
            if hits:
                _,x,y,w,h=hits[0]; ox,oy=origin
                px=x+min(w-1,round(w*s['offset'][0])); py=y+min(h-1,round(h*s['offset'][1]))
                return dict(found=True,status='found',reason='발견',score=1.,scale=1,second=0,
                            box=(x+ox,y+oy,w,h),point=(px+ox,py+oy),method='exact_rgb',image=key)
        return None

    def probe_near_anchor(self,s,shared_frame,options):
        anchor=s['anchor']
        found=self.probe_one(s,anchor['image'],shared_frame=shared_frame,**options)
        if not found['found']:
            return dict(found,found=False,box=None,point=None)
        frame,_,origin=self.probe_cache.frame
        # A landmark found by its text outline reports the outline's box.
        ax,ay,aw,ah=_full_box(found,self.templates[anchor['image']])
        scale=found.get('scale',1) or 1
        target=self.templates[s['image']]
        cx=ax+aw/2+anchor.get('dx',0)*scale; cy=ay+ah/2+anchor.get('dy',0)*scale
        w=max(target.width*scale*3,target.width*scale+60); h=max(target.height*scale*3,target.height*scale+40)
        ox,oy=origin
        left=max(ox,round(cx-w/2)); top=max(oy,round(cy-h/2))
        right=min(ox+frame.width,round(cx+w/2)); bottom=min(oy+frame.height,round(cy+h/2))
        if right-left<4 or bottom-top<4:
            return dict(found,found=False,status='not_found',box=None,point=None)
        rect=(left,top,right-left,bottom-top)
        crop=frame.crop((left-ox,top-oy,right-ox,bottom-oy))
        near=dict(s,roi=list(rect),window_scope=False,roi_rel=None,monitor=None)
        return self.probe_one(near,None,exact_frame=(crop,list(rect)),**options)

    def probe_one(self,s,image=None,*,shared_frame=None,diagnostic=True,budget=1,quick=False,
                  checkpoint=None,runtime_capture=None,exact_frame=None,heavy=True):
        roi=self.area(s) if exact_frame is None else exact_frame[1]
        desktop_rect=None
        if self.native_capture and (roi is None or shared_frame is not None):
            from desktop import bounds
            desktop_rect=bounds()
        if exact_frame is not None:
            frame=exact_frame[0]
        elif shared_frame is not None:
            frame=shared_frame
        elif self.shared_capture is not None:
            try:
                frame=self.shared_capture.read(roi,self.capture)
            except Exception as error:
                raise CaptureError(str(error)) from error
        elif runtime_capture is not None:
            frame=runtime_capture.read(roi,self.capture)
        else:
            frame=self.capture(roi)
        if exact_frame is None and desktop_rect is not None and (frame.size!=tuple(desktop_rect[2:]) or bounds()!=desktop_rect):
            raise CaptureError('화면 배치 변경 중 · 캡처를 다시 확인합니다')
        if exact_frame is None and shared_frame is not None and roi:
            ox,oy=desktop_rect[:2] if desktop_rect is not None else (0,0)
            x,y,w,h=roi
            frame=frame.crop((x-ox,y-oy,x-ox+w,y-oy+h))
        if min(frame.size)<2: raise CaptureError('화면 캡처 크기 오류')
        asset=self.p['images'][image or s['image']]
        template=self.templates[image or s['image']]
        if (s['kind']=='condition' or s.get('repeat_while_visible') or
                template.silhouette is None) and not frame.getbbox():
            raise CaptureError('화면 판정 불가: 검은 화면')
        source_dpi=asset.get('dpi')
        cancel=checkpoint or (lambda:self.check(False))
        if self.native_capture:
            from desktop import monitors, bounds, capture_metadata
            if roi:
                dpi=capture_metadata(roi).get('dpi',96)
                regions=[dict(rect=roi,dpi=dpi,device='지정 영역')];origin=roi[:2]
            else:
                regions=monitors();origin=desktop_rect[:2]
                ox,oy,width,height=desktop_rect
                if bounds()!=desktop_rect or any(
                        not (ox<=x<x+w<=ox+width and oy<=y<y+h<=oy+height)
                        for x,y,w,h in (region['rect'] for region in regions)):
                    raise CaptureError('화면 배치 변경 중 · 캡처를 다시 확인합니다')
            key = (image or s['image'],tuple(origin),repr(regions),tuple(s['scales']),
                   s['threshold'],tuple(s['offset']),budget,quick,s.get('color_match',True),heavy)
            scope=tuple(roi) if roi else None
            banks=getattr(self.probe_cache,'banks',None)
            if banks is None:
                self.probe_cache.banks=banks={}
            bank=banks.get(scope)
            if bank is None or (bank[0] is not frame and (
                    runtime_capture is not None or self.shared_capture is not None or bank[0]!=frame)):
                if scope not in banks and len(banks)>=3:
                    banks.pop(next(iter(banks)))
                bank=(frame,{})
                banks[scope]=bank
            results=bank[1]
            r=results.get(key)
            if r is None and image is None and self.learned.get(s['id']):
                r=self.probe_learned(s,frame,origin,cancel)
                if r is not None:
                    results[key]=r.copy()
            if r is None:
                r=self.search_changed(frame,template,regions,origin,s,source_dpi,key,cancel,
                                      dict(budget=budget,quick=quick,fast=True,
                                           color=s.get('color_match',True),heavy=heavy))
                if len(results)>=48:
                    results.pop(next(iter(results)))
                results[key]=r.copy()
            else:
                r=r.copy()
        else:
            r=match(frame,template,s['threshold'],s['scales'],s['offset'],cancel,
                    color=s.get('color_match',True))
            if r['box'] and roi:
                x,y,w,h=r['box']; px,py=r['point']
                r.update(box=(x+roi[0],y+roi[1],w,h),point=(px+roi[0],py+roi[1]))
        used_origin=tuple(roi[:2]) if roi else (tuple(origin) if self.native_capture else (0,0))
        self.probe_cache.frame=(frame,roi,used_origin)
        if diagnostic:
            self.last_frame=frame
            self.last_origin=used_origin
            self.last_detection=r
        return r
    def search_changed(self,frame,template,regions,origin,s,source_dpi,key,cancel,options):
        """search_regions, but only over the changed part of the screen when
        the last search of this same area found nothing (see dirty_tiles)."""
        from dirty_tiles import changed_rects, empty, margin_for, regions_for
        args=(s['scales'],source_dpi,s['threshold'],s['offset'],cancel)
        store=getattr(self.probe_cache,'dirty',None)
        if store is None:
            store=self.probe_cache.dirty={}
        cached=getattr(self.probe_cache,'dirty_pixels',None)
        if cached is not None and cached[0] is frame:
            pixels=cached[1]
        else:
            pixels=np.asarray(frame)
            self.probe_cache.dirty_pixels=(frame,pixels)
        old=store.get(key) if DIRTY_TILES else None
        r=None
        if old is not None:
            rects=changed_rects(old[0],pixels,margin_for(template,s['scales'],source_dpi,regions))
            if rects==[]:
                r=old[1].copy()
            elif rects is not None:
                part=regions_for(rects,regions,origin)
                area=sum(r_['rect'][2]*r_['rect'][3] for r_ in regions)
                if not part:
                    r=old[1].copy()
                elif sum(p_['rect'][2]*p_['rect'][3] for p_ in part)<=.5*area:
                    trial=search_regions(frame,template,part,origin,*args,**options)
                    if empty(trial):
                        r=old[1].copy()
        if r is None:
            r=search_regions(frame,template,regions,origin,*args,**options)
        if empty(r):
            store.pop(key,None)
            store[key]=(pixels,r.copy())
            # Keep at most DIRTY_BYTES of remembered screens per search thread
            # (screens shared by several keys count once); the newest stays.
            while len(store)>1:
                arrays={id(v[0]):v[0].nbytes for v in store.values()}
                if sum(arrays.values())<=DIRTY_BYTES:
                    break
                store.pop(next(iter(store)))
        else:
            store.pop(key,None)
        return r

    def note_change(self,sid,changed):
        """Track, per step, since when its screen has been still."""
        if changed is None:
            return
        if changed:
            self.still_since.pop(sid,None)
        else:
            self.still_since.setdefault(sid,time.monotonic())

    def saving(self,sid):
        since=self.still_since.get(sid)
        return SAVER and since is not None and time.monotonic()-since>=SAVER_AFTER

    def poll_interval(self,sid,base):
        return max(base,SAVER_INTERVAL) if self.saving(sid) else base

    def confirm_target(self, s, previous):
        if previous.get('method')=='uia':
            again=self.probe_control(s,False)
            return again['point'] if again else None
        x,y,w,h = previous['box']
        margin=8
        if self.native_capture:
            from desktop import bounds
            bx,by,bw,bh = self.area(s) or bounds()
            left,top = max(bx,x-margin),max(by,y-margin)
            right,bottom = min(bx+bw,x+w+margin),min(by+bh,y+h+margin)
            if right-left < w or bottom-top < h:
                return None
            rect = (left,top,right-left,bottom-top)
            if self.shared_capture is not None:
                try:
                    frame=self.shared_capture.confirm(rect,self.capture)
                except Exception as error:
                    raise CaptureError(str(error)) from error
            else:
                frame = (self.runtime_capture.confirm(rect,self.capture)
                         if self.runtime_capture is not None else self.capture(rect))
        else:
            area = self.area(s)
            frame = self.capture(area)
            left,top = area[:2] if area else (0,0)
        if not frame.getbbox():
            if s['kind']!='condition' and self.templates[previous.get('image') or s['image']].silhouette is not None:
                return None
            raise CaptureError('화면 판정 불가: 검은 화면')
        local = dict(previous,box=(x-left,y-top,w,h))
        result=recheck(frame,self.templates[previous.get('image') or s['image']],local,s['threshold'],s['offset'],
                       lambda:self.check(False),color=s.get('color_match',True))
        if not result['found']:
            return None
        px,py=result['point']
        return px+left,py+top

    def area(self,s):
        """Search rectangle: the remembered window when the step is limited to
        it, otherwise the selected region (None means every monitor)."""
        if s.get('window_scope') and s.get('window'):
            from desktop import bounds
            from window_scope import find_window
            rect = find_window(s['window'], bounds())
            if rect is None:
                raise WindowMissing('대상 창을 기다리는 중입니다')
            return rect
        if not (s.get('monitor') or s.get('roi_rel')) or s['id'] in self.scope_override:
            return s['roi']
        from search_scope import resolve
        if self.layout is not None:
            desktop_rect,displays,find_rect=self.layout()
        else:
            from desktop import bounds, monitors
            from window_scope import window_rect
            desktop_rect,displays,find_rect=bounds(),monitors(),window_rect
        rect,note=resolve(s,desktop_rect,displays,find_rect)
        if note and s['id'] not in self.scope_notes:
            self.scope_notes.add(s['id'])
            self.emit('log',f'{s["name"]} · {note}')
        return rect

    def check(self,monitor=True):
        if self.cancel.is_set(): raise Halt()
        pause_start=time.monotonic()
        if self.paused.is_set():
            # Nothing stays pressed while paused; it is pressed again on resume.
            held=self.suspend_inputs()
            while self.paused.is_set():
                if self.cancel.wait(.05): raise Halt()
            self.resume_inputs(held)
        self.paused_time+=time.monotonic()-pause_start
        if monitor and self.watch_thread is None:
            self.observe_routes()
        now=time.monotonic()
        if monitor and self.watch_thread is None and now-self.last_watch>.15:
            self.last_watch=now
            for w in self.watches:
                if not w['s']['watch'] or w['s']['watch_timing']!='during' or w['latched']: continue
                try:
                    r=self.probe(w['s'],w['s']['watch'])
                except CaptureError:
                    w['hits']=0
                    continue
                w['hits']=w['hits']+1 if r['found'] else 0
                if w['hits']>=w['s']['stable']: w['latched']=True
    def sleep(self,seconds,monitor=True):
        left=seconds
        while left>0:
            self.check(monitor)
            if monitor:
                self.commit_route()
            start=time.monotonic()
            self.cancel.wait(min(.03,left))
            left-=time.monotonic()-start
    def boundary(self):
        self.commit_route()
        if self.gesture_held:
            return
        for w in self.watches:
            if w['latched'] and w['s']['watch_apply']=='action': raise Flow(w['s']['watch_action'],w['s']['id'])

    def press(self,kind,name,down):
        """Send one key or mouse button change and keep track of what is held."""
        token=(kind,name)
        if self.output:
            self.output('raw',kind,name,down)
        else:
            inp=self.input
            if kind=='key':
                inp.key(name,down)
            else:
                inp.mouse_button(getattr(inp.buttons,name),down)
        if down:
            if token not in self.pressed:
                self.pressed.append(token)
        elif token in self.pressed:
            self.pressed.remove(token)

    def release_pressed(self,tokens):
        """Let go of keys or buttons held by an action, if still held
        (a pause may already have released them)."""
        first=None
        for kind,name in tokens:
            if (kind,name) in self.pressed:
                try:
                    self.press(kind,name,False)
                except Exception as error:
                    first=first or error
        if first is not None:
            raise first

    def suspend_inputs(self):
        if not self.pressed:
            return None
        position=None
        if not self.output and any(kind=='button' for kind,_ in self.pressed):
            try:
                position=tuple(self.input.mouse.position)
            except Exception:
                position=None
        held=list(self.pressed)
        for kind,name in reversed(held):
            try:
                self.press(kind,name,False)
            except Exception as error:
                self.emit('log',f'일시정지 중 입력 해제 실패 · {report("일시정지 해제",error)}')
        self.emit('log','일시정지 · 누르고 있던 키와 버튼을 뗐습니다')
        return held,position

    def resume_inputs(self,state):
        if not state:
            return
        held,position=state
        if position is not None:
            try:
                self.input.move_to(*position)
            except Exception:
                pass
        for kind,name in held:
            self.press(kind,name,True)
        self.emit('log','계속 · 떼었던 키와 버튼을 다시 눌렀습니다')

    def wait_for_pointer_target(self,x,y):
        if self.editor_at is None or not self.editor_at(x,y):
            return False
        self.emit('input_blocked',None)
        try:
            while self.editor_at(x,y):
                self.sleep(.05)
            self.check()
            self.boundary()
            return True
        finally:
            self.emit('input_clear',None)

    def input_turn(self):
        self.check(False)
        return self.input_gate.turn(self.cancel) if self.input_gate else nullcontext()

    def guard_elevated(self,kind,args):
        """Stop with a clear reason instead of sending input that Windows
        would drop: the receiving window runs as administrator."""
        import elevation
        from automation_errors import ElevatedWindow
        try:
            if kind in ('click','configured_click','drag'):
                blocked=elevation.higher_at(*args[:2])
            elif kind=='event' and 'x' in args[0] and 'y' in args[0] and not args[0].get('anchor'):
                blocked=elevation.higher_at(args[0]['x'],args[0]['y'])
            elif kind in ('key','hold','text') or (kind=='event' and args[0]['type']=='key'):
                blocked=elevation.higher_focus()
            else:
                blocked=False
        except (OSError,ValueError,KeyError,TypeError):
            blocked=False
        if blocked:
            raise ElevatedWindow(f'관리자 권한 창 · {kind}')

    def send(self,kind,*args,revalidate=None,retry_pointer=None):
        with self.input_turn():
            self.send_input(kind,*args,revalidate=revalidate,retry_pointer=retry_pointer)

    def send_input(self,kind,*args,revalidate=None,retry_pointer=None):
        self.check()
        self.boundary()
        self.route_frame=None
        if kind=='configured_click' and self.input_gate and revalidate is not None:
            args=(*revalidate(),*args[2:])
        if self.output: self.output(kind,*args); return
        self.guard_elevated(kind,args)
        from desktop import Input
        if not hasattr(self,'input'):self.input=Input()
        inp=self.input
        if kind=='click':
            self.wait_for_pointer_target(*args[:2])
            inp.click_at(*args[:2],inp.buttons.left);return
        if kind=='configured_click':
            x,y,button,clicks,interval=args
            for i in range(clicks):
                if i:
                    self.check()
                    self.boundary()
                    if revalidate is not None:
                        x,y=revalidate()
                while True:
                    if self.wait_for_pointer_target(x,y) and revalidate is not None:
                        x,y=revalidate()
                        continue
                    self.check(False)
                    try:
                        inp.click_at(x,y,getattr(inp.buttons,button))
                    except PointerMoved as error:
                        if retry_pointer is None:
                            raise
                        self.report_wait(retry_pointer,0,'moved',public_message(error))
                        self.sleep(.10)
                        x,y=revalidate()
                    else:
                        break
                if i+1<clicks:self.sleep(interval)
            return
        if kind=='drag':
            x,y,x2,y2,duration=args
            self.wait_for_pointer_target(x,y)
            inp.mouse.position=(x,y)
            self.press('button','left',True)
            try:
                for i in range(1,61):self.sleep(duration/60);inp.mouse.position=(round(x+(x2-x)*i/60),round(y+(y2-y)*i/60))
            finally:self.release_pressed([('button','left')])
            return
        if kind in ('key','hold'):
            keys=args[0].split('+')
            try:
                for key in keys:self.press('key',key,True)
                if kind=='hold':self.sleep(args[1])
            finally:
                self.release_pressed([('key',key) for key in reversed(keys)])
            return
        if kind=='text':
            # One character at a time, so stop and pause take effect mid-text.
            for character in args[0]:
                self.check(False)
                inp.keys.type(character)
            return
        if kind=='scroll':
            self.wait_for_pointer_target(*inp.mouse.position)
            inp.mouse.scroll(0,args[0]);return
        if kind=='event':
            e=args[0]
            guard=self.wait_for_pointer_target if e['type']=='scroll' or e.get('down',False) else None
            if 'x' in e and 'y' in e:
                if e.get('anchor'):
                    from screen_ui import resolve
                    point=resolve(e['anchor'],e['type']=='scroll' or e.get('down',False),
                                  activate=e['type']=='mouse' and e.get('down',False),
                                  wait_if_covered=guard)
                else:
                    point=(e['x'],e['y'])
                    if guard:
                        guard(*point)
                inp.move_to(*point)
            elif e['type']=='scroll':
                self.wait_for_pointer_target(*inp.mouse.position)
            if e['type']=='mouse':
                self.press('button',e['button'],e['down'])
            elif e['type']=='scroll':inp.mouse.scroll(e.get('dx',0),e['dy'])
            elif e['type']=='key':
                if e.get('target') and (e['down'] or ('key',e['key']) not in self.gesture_held):
                    from screen_ui import focus_window
                    focus_window(e['target'])
                if 'korean_mode' in e:
                    from keyboard_ime import restore_korean_mode
                    mode=e['korean_mode']
                    if not restore_korean_mode(mode) and mode:
                        raise RuntimeError('대상 창에서 한글 입력 모드를 사용할 수 없습니다.')
                self.press('key',f'vk:{e["vk"]}' if 'vk' in e else e['key'],e['down'])
            return
    def replay_events(self,events,step_id=None):
        turn=ExitStack()
        try:
            for e in events:
                self.sleep(e['delay'])
                wait_started=None
                while True:
                    try:
                        if self.input_gate:
                            if not self.gesture_held:
                                turn.enter_context(self.input_turn())
                            self.send_input('event',e)
                        else:
                            self.send('event',e)
                        if wait_started is not None:
                            self.emit('active',step_id)
                            self.emit('log','대상 창이 다시 사용 가능해져 녹화 동작을 계속합니다.')
                        break
                    except TargetUnavailable as error:
                        repeating = self.continuous or self.visible_repeat_depth or self.repeat is not None
                        if not repeating or step_id is None:
                            raise
                        if self.gesture_held:
                            self.emit('log',f'대상 창이 가려져 진행 중이던 녹화 동작을 중단했습니다. · {public_message(error)}')
                            return False
                        turn.close()
                        now=time.monotonic()
                        if wait_started is None:
                            wait_started=now
                            self.emit('log',f'대상 창 대기 · {public_message(error)}')
                        self.report_wait(step_id,int(now-wait_started),'target_unavailable',public_message(error))
                        self.sleep(.15)
                if e['type'] in ('mouse','key'):
                    token=(e['type'],e.get('button',e.get('key')))
                    if e['down']:
                        self.gesture_held.add(token)
                    else:
                        self.gesture_held.discard(token)
                if not self.gesture_held:
                    turn.close()
        finally:
            try:
                if self.gesture_held and getattr(self,'input',None):
                    self.input.release()
            finally:
                self.gesture_held.clear()
                turn.close()

    def wait_image(self,s):
        capture = None
        if self.native_capture and self.output is None and self.shared_capture is None:
            from runtime_capture import RuntimeCapture
            if self.runtime_capture is None:
                self.runtime_capture = RuntimeCapture()
            capture = self.runtime_capture
        if (not self.native_capture or s['kind'] not in ('image','wait')
                or (s['image_mode']=='once' and not repeat_waits_for_image(s,self.continuous))):
            return self.poll_image(s,runtime_capture=capture)
        stop=threading.Event()
        try:
            return self.poll_image(s, recovery_stop=stop,runtime_capture=capture)
        finally:
            stop.set()

    def start_image_recovery(self,step,stop,result,frame=None,heavy=True):
        def checkpoint():
            if stop.is_set() or self.cancel.is_set() or self.paused.is_set():
                raise Halt()
        try:
            candidate=self.probe(step,shared_frame=frame,diagnostic=False,checkpoint=checkpoint,budget=2,
                                 heavy=heavy)
            if candidate['found'] and not stop.is_set():
                result.append(candidate)
        except (Halt,CaptureError):
            pass
        except Exception as error:
            result.append(error)

    def poll_image(self,s,recovery_stop=None,runtime_capture=None):
        if self.carried and self.carried[0]==s['id']:
            _,result=self.carried
            self.carried=None
            return result
        retry_missing=repeat_waits_for_image(s,self.continuous)
        once=s['kind'] not in ('image','wait') or (s['image_mode']=='once' and not retry_missing)
        budget=1
        checks=0
        elapsed=0.
        hits=0
        old=None
        previous=None
        recovered=[]
        next_recovery=time.monotonic()+(.16 if not scoped(s) else .32)
        recovery_frame=None
        light_frame=None
        outage_started=None
        from stillness import Stillness
        stillness=Stillness()
        still_checked=0.
        full_at=0.
        last_empty=None
        self.still_since.pop(s['id'],None)
        while True:
            started=time.monotonic()
            glanced=False
            paused=self.paused_time
            self.check()
            if self.paused_time!=paused:
                recovery_frame=None
            self.boundary()
            quick=False
            try:
                point=self.confirm_target(s,previous) if self.native_capture and hits and previous else None
                if point is None:
                    quick=recovery_stop is not None
                    candidate=recovered.pop() if recovered else None
                    if isinstance(candidate,Exception):
                        raise candidate
                    point=self.confirm_target(s,candidate) if candidate else None
                    if point is not None:
                        x,y,w,h=candidate['box']
                        px,py=candidate['point']
                        r=dict(candidate,point=point,box=(x+point[0]-px,y+point[1]-py,w,h))
                    else:
                        r=None
                        if (last_empty is not None and self.saving(s['id'])
                                and started-full_at<SAVER_FULL and not recovered):
                            # Saver: one cheap look at the screen; nothing new
                            # outside the always-changing spots -> same answer.
                            glance=self.capture(None)
                            glanced=True
                            changed=stillness.update(glance)
                            still_checked=time.monotonic()
                            self.note_change(s['id'],changed)
                            if changed is False:
                                r=dict(last_empty)
                        if r is None:
                            glanced=False
                            if runtime_capture is not None:
                                r=self.probe(s,budget=budget,quick=quick,runtime_capture=runtime_capture)
                            else:
                                r=self.probe(s,budget=budget,quick=quick)
                            full_at=time.monotonic()
                            last_empty=None if r['found'] else dict(r)
                    if quick and recovery_stop and not glanced and not r['found'] and checks>=2 and started>=next_recovery and (
                            self.recovery_thread is None or not self.recovery_thread.is_alive()):
                        frame = self.last_frame
                        # The last, most expensive rescue pass runs at most every
                        # HEAVY_EVERY seconds per step: it finds rare targets
                        # (blurred or tiny icons), and waiting screens otherwise
                        # spend most of their CPU there. An unchanged screen that
                        # only had the light pass still gets the heavy one.
                        every=SAVER_HEAVY if self.saving(s['id']) else HEAVY_EVERY
                        due=time.monotonic()-self.heavy_at.get(s['id'],-1e9)>=every
                        if (runtime_capture is None or frame is None or frame is not recovery_frame
                                or (due and light_frame is frame)):
                            recovery_frame = frame
                            light_frame = None if due else frame
                            if due:
                                self.heavy_at[s['id']]=time.monotonic()
                            shared = frame if not scoped(s) else None
                            worker=threading.Thread(target=self.start_image_recovery,
                                                    args=(s,recovery_stop,recovered,shared,due),
                                                    daemon=True,
                                                    name='ImageMacro precise search')
                            try:
                                worker.start()
                            except (OSError,RuntimeError) as error:
                                self.emit('log',f'백그라운드 검색 시작 실패 · 일반 검색으로 계속 · {report("백그라운드 검색",error)}')
                                recovery_stop=None
                            else:
                                self.recovery_thread=worker
                        next_recovery=time.monotonic()+(SAVER_RECOVERY if self.saving(s['id']) else .18)
                else:
                    x,y,w,h=previous['box']
                    px,py=previous['point']
                    r=dict(previous,point=point,box=(x+point[0]-px,y+point[1]-py,w,h))
            except CaptureError as error:
                if self.continuous or retry_missing:
                    hits,old,previous=0,None,None
                    self.last_frame=None
                    if outage_started is None:
                        outage_started=time.monotonic()
                        self.emit('log',f'{s["name"]} · 화면 읽기 중단 · {report("화면 읽기",error)}')
                    self.report_wait(s['id'],int(time.monotonic()-outage_started),
                                     'target_unavailable' if isinstance(error,WindowMissing) else 'capture_error',public_message(error))
                    self.sleep(.10)
                    continue
                if once or not s.get('wait_forever'):
                    raise
                self.last_frame=None
                r=dict(found=False,status='capture_error',point=None,reason=public_message(error),score=0.)
            if outage_started is not None:
                self.emit('log',f'{s["name"]} · 화면 읽기 복구')
                outage_started=None
            checks+=1
            now=time.monotonic()
            if not glanced and self.last_frame is not None and now-still_checked>=STILL_EVERY:
                still_checked=now
                changed=stillness.update(self.last_frame)
                saving=self.saving(s['id'])
                self.note_change(s['id'],changed)
                if saving and changed:
                    next_recovery=now  # the screen moved again: search fully at once
            status=r.get('status')
            if once and status in ('ambiguous','insufficient','incomplete','capture_error'):
                raise RuntimeError(public_failure(status))
            point=r['point']
            near=old is not None and point is not None and max(abs(a-b) for a,b in zip(point,old))<8
            hits=(hits+1 if near else 1) if r['found'] else 0
            old=point
            previous=r if r['found'] else None
            if once or hits>=s['stable']:
                if r['found']:
                    with self.route_lock:
                        self.seen_images.add(s['id'])
                    self.learn(s,r)
                return r
            budget=min(8,budget*2) if status=='incomplete' and not quick and checks>2 else 1
            self.report_wait(s['id'],round(elapsed),status,r['reason'])
            interval = self.poll_interval(s['id'],.010 if recovery_stop is not None else .045)
            self.sleep(max(0,interval-(time.monotonic()-started)))
            elapsed+=time.monotonic()-started-(self.paused_time-paused)
            if not retry_missing and not s.get('wait_forever') and elapsed>=s['timeout']:
                if s['kind']=='wait' or status in ('ambiguous','insufficient','incomplete'):
                    raise TimeoutError(public_failure(status))
                return dict(r,found=False)

    def locate_click(self,source,result,action,retry):
        settings=dict(source,offset=action['offset'] if action.get('configured_target') or action is source else source['offset'])
        repeat=source.get('repeat_while_visible',False)
        while result['found']:
            try:
                point=self.confirm_target(settings,result)
            except CaptureError:
                if (self.continuous or retry) and not repeat:
                    self.report_wait(action['id'],0,'capture_error','클릭 위치를 읽을 수 있을 때까지 기다립니다.')
                    self.sleep(.10)
                    continue
                if not retry and not repeat:
                    raise
                point=None
            if point is not None:
                if self.wait_for_pointer_target(*point):
                    continue
                return point,result
            if not (repeat or retry):
                break
            self.report_wait(action['id'],0,'moved','클릭 위치를 새 화면에서 확인합니다.')
            if repeat:
                # A changed scene ends this card; do not replay earlier
                # actions or click the original coordinates.
                result=self.verify_disappearance(source,result,self.next_image(source),local=False)
                if result is None:
                    raise ImageLeft(source['id'])
            else:
                self.sleep(.025)
                result=self.wait_image(source)
            self.results[source['id']]=(source,result)
        raise RuntimeError('클릭 직전 대상이 이동하거나 사라짐')

    def click_detected_image(self,source,result,action,retry=False):
        if self.input_gate:
            self.parallel_image_click(source,result,action,retry)
            return
        point,result=self.locate_click(source,result,action,retry)
        def revalidate():
            nonlocal result
            new_point,result=self.locate_click(source,result,action,retry)
            return new_point
        self.emit('log',f'{source["name"]} · 클릭 위치 확인 · {point}')
        self.send('configured_click',*point,action['button'],action['clicks'],action['interval'],
                  revalidate=revalidate,
                  retry_pointer=action['id'] if self.continuous or source.get('repeat_while_visible') else None)
        self.emit('log',f'{source["name"]} · 클릭 입력 전달')

    def parallel_image_click(self,source,result,action,retry):
        settings=dict(source,offset=action['offset'] if action.get('configured_target') or action is source
                      else source['offset'])

        def confirm():
            try:
                point=self.confirm_target(settings,result)
            except CaptureError:
                point=None
            if point is None:
                raise InputTargetChanged()
            return point

        for index in range(action['clicks']):
            if index:
                self.sleep(action['interval'])
            while True:
                try:
                    self.send('configured_click',*result['point'],action['button'],1,0,
                              revalidate=confirm)
                    break
                except (InputTargetChanged,PointerMoved):
                    if index:
                        self.emit('log','대상이 바뀌어 남은 클릭을 취소했습니다.')
                        return
                    if not (retry or source.get('repeat_while_visible')):
                        self.emit('log','입력 차례에 이미지가 사라져 클릭하지 않았습니다.')
                        raise ImageLeft(source['id']) if source['kind']=='image' else RuntimeError(
                            '클릭 직전 이미지가 사라졌습니다.')
                    _,result=self.locate_click(source,result,action,retry)
        self.emit('log',f'{source["name"]} · 클릭 입력 전달')

    def presence(self, image, previous=None, *, budget=1):
        if previous and previous.get('box') and not image.get('repeat_while_visible'):
            point=self.confirm_target(image,previous)
            if point is not None:
                x,y,w,h=previous['box']
                px,py=previous['point']
                return dict(previous,point=point,box=(x+point[0]-px,y+point[1]-py,w,h))
        return self.probe(image,budget=budget)

    def verify_disappearance(self, image, result, following=None, *, local=True):
        misses=0
        missing_since=None
        # A visible group can briefly lose its image during redraws or overlays.
        absence_grace=.75 if self.native_capture and image.get('repeat_while_visible') else 0.
        uncertain=0
        budget=1
        next_hits=0
        next_checks=0
        next_candidate=None
        delay=.025
        while True:
            self.sleep(delay)
            delay=.025
            if following:
                next_checks+=1
                detected=self.wait_image_candidate(following)
                if detected:
                    near=next_candidate and max(abs(a-b) for a,b in zip(detected['point'],next_candidate['point']))<8
                    next_hits=next_hits+1 if near else 1
                    next_candidate=detected
                    if next_hits>=following['stable']:
                        self.carried=(following['id'],detected)
                        self.emit('log',f'{following["name"]} · 다음 이미지 발견')
                        return None
                else:
                    next_hits=0
                    next_candidate=None
            try:
                if (absence_grace and missing_since is not None
                        and time.monotonic()-self.paused_time-missing_since>=absence_grace):
                    budget=max(2,budget)
                current=self.presence(image,result if local else None,budget=budget)
            except CaptureError:
                current=dict(found=False,status='capture_error',reason='화면을 읽을 수 없습니다')
            if current['found']:
                missing_since=None
                misses=0
                if next_hits and next_checks<following['stable']:
                    result=current
                    continue
                return current
            if current['status']=='not_found':
                now=time.monotonic()-self.paused_time
                if missing_since is None:
                    missing_since=now
                misses+=1
                uncertain=0
                if misses>=2 and now-missing_since>=absence_grace:
                    if absence_grace and budget<2:
                        budget=2
                        delay=0
                        continue
                    break
                budget=1
                self.report_wait(image['id'],int(now-missing_since),'disappearing',
                                 '대상이 다시 보이는지 확인합니다')
                if absence_grace:
                    # Sample again at the cutoff instead of waiting another full poll.
                    delay=min(.05,absence_grace-(now-missing_since))
                elif self.native_capture:
                    self.sleep(.10)
            else:
                misses=0
                missing_since=None
                uncertain+=1
                budget=min(8,budget*2) if current['status']=='incomplete' else 1
                self.report_wait(image['id'],0,current['status'],current['reason'])
                if uncertain>=20 and not (self.continuous or image.get('repeat_while_visible')):
                    raise RuntimeError(public_failure(current['status']))
        self.emit('log',f'{image["name"]} · 사라짐 확인')
        return None

    def next_image(self, image):
        if not image.get('advance_on_next') or self.position is None:
            return None
        if self.top_steps[self.position]['id'] != image['id']:
            return None
        step=next((step for step in self.top_steps[self.position+1:] if step['enabled']),None)
        return step if step and step['kind']=='image' else None

    def retry_image_click(self, image):
        return (repeat_waits_for_image(image,self.continuous)
                or (image['image_mode']=='wait' and image.get('wait_forever',False)))

    def execute_image_actions(self, image, result):
        uid=image['id']
        repeat=image.get('repeat_while_visible',False)
        iteration=1
        self.visible_repeat_depth+=int(repeat)
        try:
            while True:
                self.results[uid]=(image,result)
                if repeat:
                    self.emit('image_iteration',(uid,iteration))
                try:
                    if image['image_action']=='click':
                        self.click_detected_image(image,result,image,retry=self.retry_image_click(image))
                    self.execute(image['children'])
                except ImageLeft as error:
                    if error.image_id!=uid:
                        raise
                    return
                if not repeat:
                    return
                result=self.verify_disappearance(image,self.results[uid][1],self.next_image(image))
                if result is None:
                    return
                iteration+=1
        finally:
            self.visible_repeat_depth-=int(repeat)

    def wait_image_candidate(self,image):
        try:
            result=self.probe(image)
        except CaptureError:
            return None
        return result if result['found'] else None

    def report_wait(self,uid,seconds,status,reason):
        event=(uid,seconds,status,reason)
        if event!=getattr(self,'last_wait_event',None):
            self.last_wait_event=event
            self.emit('waiting',event)

    def execute(self,items):
        for s in items:
            self.check(); self.boundary()
            if not s['enabled']: continue
            self.last_wait_event=None
            self.emit('active',s['id']); k=s['kind']
            try:
                self.sleep(s.get('before',0))
                self.in_action=k in ('record','point','drag','key','hold','text','scroll','click')
                if k in ('image','wait','find','condition'):
                    r=self.wait_image(s)
                    self.results[s['id']]=(s,r)
                    if r['found']:
                        label='대상 후보 발견' if k=='image' else '인식 완료'
                        self.emit('log',f'{s["name"]} · {label} · {r.get("scale",1):.0%} · 위치 {r.get("point")}')
                    if k=='image':
                        if r['found']:
                            self.execute_image_actions(s,r)
                        elif s['otherwise']:self.execute(s['otherwise'])
                        else:
                            scope = ('모든 모니터' if not scoped(s) else
                                     '대상 창' if s.get('window_scope') and s.get('window') else '지정 영역')
                            raise TimeoutError(f'{public_failure(r.get("status"))} · {scope}')
                    elif k=='condition': self.execute(s['children'] if r['found'] else s['otherwise'])
                    elif not r['found']: raise RuntimeError(public_failure(r.get('status')))
                elif k=='click':
                    source=self.results.get(s['source'])
                    if not source or not source[1]['found']:
                        raise RuntimeError('클릭할 인식 결과가 없습니다.')
                    image,found=source
                    retry=self.retry_image_click(image)
                    if s.get('configured_target') or self.input_gate:
                        self.click_detected_image(image,found,s,retry=retry)
                    else:
                        point,_=self.locate_click(image,found,s,retry)
                        self.send('click',*point)
                elif k=='point': self.send('configured_click',s['x'],s['y'],s['button'],s['clicks'],s['interval'])
                elif k=='drag': self.send('drag',s['x'],s['y'],s['x2'],s['y2'],max(.1,s['seconds']))
                elif k=='key': self.send('key',s['key'])
                elif k=='hold':self.send('hold',s['key'],s['seconds'])
                elif k=='text':self.send('text',s['text'])
                elif k=='scroll':self.send('scroll',s['scroll'])
                elif k=='delay': self.sleep(s['seconds'])
                elif k=='value_set':
                    name=s['var'].strip()
                    old=self.values.get(name,0)
                    self.values[name]=s['amount'] if s['op']=='set' else old+s['amount']
                    self.emit('log',f'{name} = {self.values[name]}')
                elif k=='value_if':
                    name=s['var'].strip()
                    holds=value_holds(self.values.get(name,0),s['test'],s['amount'])
                    self.emit('log',f'{name} {self.values.get(name,0)} · {s["amount"]} {VALUE_TESTS[s["test"]]} · {"맞음" if holds else "아님"}')
                    self.execute(s['children'] if holds else s['otherwise'])
                elif k=='record':
                    if self.replay_events(s['events'],s['id']) is False:
                        self.in_action=False
                        self.emit('step_skipped',s['id'])
                        self.boundary()
                        continue
                elif k=='loop': self.loop(s)
                elif k in ('break','continue'): raise Flow(k)
                elif k=='stop':
                    self.emit('log',s['name']+' · 작업 순서에서 정지 요청')
                    raise Halt()
                self.in_action=False
                self.emit('step_done',s['id'])
                self.emit('log',s['name']+' · 완료'); self.boundary()
            except (Halt,Flow,Jump,ImageLeft):
                self.in_action=False
                raise
            except Exception as e:
                self.in_action=False
                said=report(f'{s["name"]} 단계 ({k})',e)
                self.emit('step_error',(s['id'],said))
                self.emit('log',s['name']+' · 오류: '+said)
                if s['failure']=='stop': raise
    def loop(self,s):
        w=dict(s=s,hits=0,latched=False)
        with self.route_lock:
            self.watches.append(w)
        self.last_watch=0
        try:
            for i in range(s['count']):
                self.emit('iteration',(s['id'],i+1,s['count']))
                self.emit('log',s['name']+f' · {i+1}/{s["count"]}회')
                try:
                    self.execute(s['children'])
                    if s['watch'] and s['watch_timing']=='after':
                        while True:
                            try:
                                w['latched']=self.probe(s,s['watch'])['found']
                                break
                            except CaptureError as error:
                                if not self.continuous:
                                    raise
                                self.report_wait(s['id'],0,'capture_error',public_message(error))
                                self.sleep(.10)
                    if w['latched']: raise Flow(s['watch_action'],s['id'])
                except Flow as f:
                    if f.action=='stop':
                        self.emit('log',s['name']+' · 감시 조건이 충족되어 정지')
                        raise Halt()
                    if f.owner and f.owner!=s['id']: raise
                    if f.action=='break': break
                    with self.route_lock:
                        w['latched']=False; w['hits']=0
        finally:
            with self.route_lock:
                self.watches.remove(w)
    def run(self):
        try:
            self.execute_workflow()
            self.emit('state','완료')
        except Halt: self.emit('state','정지됨')
        except Exception as e: self.emit('log',report('실행',e)); self.emit('state','오류')
        finally:
            self.watch_stop.set()
            if self.watch_thread:
                self.watch_thread.join(.20)
            if self.recovery_thread:
                self.recovery_thread.join(.20)
            try:
                if self.runtime_capture is not None:
                    capture,self.runtime_capture = self.runtime_capture,None
                    capture.close()
                if not self.output and hasattr(self,'input'):
                    self.input.release()
            except Exception as error:
                self.emit('log',f'입력 정리 중 오류 · {report("입력 정리",error)}')
            finally:
                self.emit('done',None)
