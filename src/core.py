"""Image Macro: portable project model, image matching and cancellable runner."""
import base64, copy, io, json, math, os, threading, time, uuid
from pathlib import Path
import numpy as np
from PIL import Image
from imacro_flow import Workflow, Jump, FailGoto, validate_flow, linked_rows
from automation_errors import (CaptureError, PointerMoved, TargetUnavailable, WindowMissing, OutOfScope,
                               Halt, InputTargetChanged, Flow, ImageLeft, LeftBeforeInput, LeftAtClick, SafetyStop,
                               InputBlocked)
# v68 (T10): a step failure of these kinds that ends the step stays a safety
# stop (SafetyStop) instead of a plain error, so a watch board whose rows
# skip their run on failure still stops everything for it.
SAFETY_ERRORS = (PointerMoved, InputTargetChanged, TargetUnavailable, InputBlocked, CaptureError, MemoryError)
from error_report import public_message, report
from macro_tabs import tab_count, tab_steps, validate_tabs
from contextlib import ExitStack, nullcontext
from desktop import MOUSE_BUTTON_LABELS
import diagnostics, front_window, key_node
from win_input import NOTCH_GAP, notches
from input_gate import LaneBundle, WindowGates
from words import after

KINDS = {'image':'이미지 작업','text':'글자 입력','scroll':'스크롤','hold':'키 누르고 있기','wait':'이미지 기다리기', 'find':'이미지 찾기', 'click':'찾은 위치 클릭',
 'point':'좌표 클릭', 'drag':'드래그', 'key':'키 입력', 'delay':'시간 대기',
 'loop':'반복 그룹', 'condition':'이미지 조건', 'break':'이 반복 탈출',
 'continue':'다음 반복', 'stop':'전체 정지', 'record':'녹화 동작',
 'value_set':'값 바꾸기', 'value_if':'값 조건', 'combo':'이미지 조합 조건',
 'area':'영역 변화 조건', 'snap':'화면 저장'}

VALUE_OPS = {'set':'정하기','add':'더하기'}
VALUE_TESTS = {'>=':'이상','<=':'이하','==':'같음','!=':'다름','>':'초과','<':'미만'}
SCHEDULE_KINDS = ('daily','every','open')
REARMS = ('disappear','interval')   # watch board: when a card may act again
# P0-02: how a repeat group ends. 'count' (the old way, with an optional
# 'watch' image that ends it when seen), 'forever' (until stopped), 'time'
# (end_seconds), 'appear' / 'disappear' (the watch image), 'combo' (end_group:
# conditions judged like an image combination). watch_timing: 'before' each
# round, 'after' each round or 'during' (between any two steps).
LOOP_ENDS = ('count','forever','time','appear','disappear','combo')
LOOP_TIMINGS = ('before','during','after')
# P1-03: one speed for the user's own waits (before, delay, retry wait, click
# interval, drag time, recorded paths). Never for searches, holds, timeouts.
SPEEDS = (.5,.75,1.,1.25,1.5)
# P1-07: what a failed step does; a 'goto' chain stops after JUMP_CAP jumps.
FAILURES = ('stop','skip','retry','goto','pause'); JUMP_CAP = 100
# v68 (P0): a watch board card that fails: the whole board stops (missing:
# boards made before), or only this run of its row (new boards).
CARD_FAILURES = ('stop','skip_run')
# T09 S4/F5: jumps are at least JUMP_GAP s apart, and only a chain counts:
# the count starts again after JUMP_WINDOW s without a jump.
JUMP_GAP, JUMP_WINDOW = .2, 60.

def value_holds(value, test, amount):
    return {'>=':value>=amount,'<=':value<=amount,'==':value==amount,
            '!=':value!=amount,'>':value>amount,'<':value<amount}[test]

def validate_schedules(p):
    items=p.get('schedules',[])
    if not isinstance(items,list) or len(items)>20: raise ValueError('예약 설정 오류')
    for item in items:
        if not isinstance(item,dict) or item.get('kind') not in SCHEDULE_KINDS: raise ValueError('예약 설정 오류')
        if type(item.get('enabled',True)) is not bool: raise ValueError('예약 설정 오류')
        work=item.get('work')          # 12-24: the id of the work it runs (none: all of them)
        if work is not None and not (isinstance(work,str) and 0<len(work)<=64): raise ValueError('예약 설정 오류')
        if item['kind']=='daily':
            at=item.get('time')
            if not isinstance(at,str) or len(at)!=5 or at[2]!=':' or not (at[:2]+at[3:]).isdigit() \
                    or int(at[:2])>23 or int(at[3:])>59:
                raise ValueError('예약 시각 오류')
        if item['kind']=='every':
            minutes=item.get('minutes')
            if type(minutes) is not int or not 1<=minutes<=1440: raise ValueError('예약 간격 오류')

HEAVY_EVERY=2.0
# v69 (overload): precise searches running beside the steps of all waiting
# nodes together. Each node had its own thread for it, so 8 nodes waiting for
# images ran 8 at once on top of the board's 6 search threads.
PRECISE_AT_ONCE=max(2,min(3,(os.cpu_count() or 4)//4))
PRECISE=threading.BoundedSemaphore(PRECISE_AT_ONCE)
PRECISE_STALE=.25       # s waited for that; older screens are read again
# v69: a one-look step whose picture could not be told apart at that moment
# looks again on new screens this long before it fails (N04: another node was
# still at that place, or two like pictures were shown for a moment; the
# whole board stopped at the first look).
UNDECIDED_LOOK,UNDECIDED_EVERY=2.,.12
# The one search that proves a picture absent before a step decides it is not
# there (time limit reached, or a one-look check that stayed undecided). On a
# busy desktop budget 8 left candidates unchecked (held, the "if not found"
# branch never ran); 256 checks them all in about the same time (12-22:
# 1.2 s against 1.4-1.8 s on a full desktop). More candidates checked: a
# stricter proof, never a weaker one.
PROOF_BUDGET=256
# After its own input a run waits this long before it decides on the screen (a
# condition, a group, a loop's end): the window has not redrawn yet, and what
# the input brings or removes would be read as absent or present (12-23: N08
# pressed F7 on the laptop, a loop 'until it appears' went round 5 times).
INPUT_SETTLE=.3
# Saver: a waiting step whose screen has not changed (outside spots that
# always change, see stillness.py) for SAVER_AFTER seconds checks every
# SAVER_INTERVAL and runs the background search at most every SAVER_RECOVERY.
SAVER=True
SAVER_AFTER=3.0
SAVER_INTERVAL=.12
SAVER_RECOVERY=1.0
LARGE_RECOVERY=1.5      # s between precise searches for a large picture (recognition_large)
RECOVERY_REST=4.         # s at most: after one it rests as long as it took, so the quick looks have the cores
SAVER_HEAVY=8.0
SAVER_FULL=2.0     # while saving, a full search still runs at least this often
STILL_EVERY=.25
DIRTY_TILES=True
DIRTY_BYTES=60*1024*1024
DIRTY_SCREENS=2      # newest screens a change record keeps per area: older ones never narrowed a search (12-23)
UI_TARGETS=True
# F01: scale_memory key of the last non-1 size any image was found at on this
# screen, tried first by images without a size of their own for this long.
SCREEN_SCALE='*screen*'
SCREEN_SCALE_AGE=120.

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
        raise ValueError('이미지를 읽을 수 없어요.') from error

def decode_image(data):
    return Image.open(io.BytesIO(base64.b64decode(data,validate=True))).convert('RGB')

IMAGE_KINDS=('auto','button','icon','image','text','photo','plain')   # every answer of image_kind.kind_of is one of these
# F5: how the user wants a target recognised, chosen in the capture window.
# 'text' (글자만) also checks that the found place reads expected_text.
CAPTURE_MODES={'auto':'자동','button':'버튼','text':'글자만','icon':'아이콘','photo':'사진·그림'}
MAX_EXPECTED_TEXT=100
OFFSET_RANGE=(-4.,5.)
MASK_SOURCES=('auto','manual','alpha')
MASK_FLOOR=.15

def encode_mask(mask):
    """Mask (255 = compare, 0 = ignore) stored next to the untouched original."""
    buf=io.BytesIO(); mask.convert('L').save(buf,format='PNG')
    return base64.b64encode(buf.getvalue()).decode('ascii')

def decode_mask(data):
    if not data:
        return None
    return Image.open(io.BytesIO(base64.b64decode(data,validate=True))).convert('L')

def model_for(asset):
    """Recognition model of a stored image with its mask and strict option."""
    from recognition_features import Model
    model=Model(decode_image(asset['data']),mask=decode_mask(asset.get('mask')),
                strict=asset.get('strict',False),alpha=decode_mask(asset.get('alpha')))
    # C01: the label text read once at registration (three OCR reads) is
    # reused, so starting a run does not read every label again.
    if isinstance(asset.get('text'),str):
        model._stable_text=asset['text']
    model.expected_text=expected_text(asset)
    return model

def expected_text(asset):
    """F5: the phrase a 'text only' target must read where it is found
    (normalized), or ''."""
    if asset.get('mode')!='text':
        return ''
    from text_ocr import normalize
    return normalize(asset.get('expected_text') or '')

def describe_asset(asset):
    """C01: the kind of a registered image ('text', 'photo', 'icon', 'button',
    'plain') and its stable label text, stored with it at registration."""
    try:
        from recognition_features import Model
        from recognition_text import stable_text
        from image_kind import kind_of
        model=Model(decode_image(asset['data']),mask=decode_mask(asset.get('mask')),
                    strict=asset.get('strict',False))
        text=stable_text(model)
        asset.update(kind=kind_of(model,text=text),text=text)
        if getattr(model,'_unanswered',False): asset.pop('text')        # the reader was busy: read when it is run, not stored as no text
    except Exception:
        asset.pop('kind',None);asset.pop('text',None)
    return asset

def project(): return dict(format='ImageMacro',version=1,images={},steps=[])

def repeat_waits_for_image(step, continuous):
    return (step['kind'] in ('image','wait') and step['failure']=='stop'
            and not step['otherwise'] and not step.get('retry_count') and (continuous or step.get('repeat_while_visible',False)))

def step_images(s):
    """Every image a step refers to: its target, watch image, other looks,
    landmark and saved surroundings."""
    found={s.get('image'),s.get('watch'),*s.get('alternates',[])}
    if s.get('conditions'):
        import combo
        found.update(c.get('image') for c in combo.leaves(s['conditions']))
    if s.get('end')=='combo':
        import loop_end
        found.update(loop_end.images(s))        # left out until 12-24: gone from a run of several works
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
    if p.get('format')!='ImageMacro' or p.get('version') not in (1,2): raise ValueError('Image Macro에서 열 수 없는 파일이에요.')
    validate_tabs(p)
    if type(p.get('keep_learned',False)) is not bool:
        raise ValueError('찾은 모양 저장 설정 오류')
    if type(p.get('repeat_on_reappear',False)) is not bool:
        raise ValueError('첫 이미지 재등장 설정 오류')
    count=p.get('workflow_repeats',1)
    if type(count) is not int or not 0<=count<=100000:
        raise ValueError('전체 반복 횟수 오류')
    import run_scope
    run_scope.validate(p.get('run_scope'))
    speed=p.get('run_speed',1.)
    if not isinstance(speed,(int,float)) or not math.isfinite(speed) or not .5<=speed<=1.5:
        raise ValueError('전체 속도는 0.5~1.5배속이에요.')
    presets=p.get('presets',[])     # P1-05
    if not isinstance(presets,list) or len(presets)>20: raise ValueError('프리셋 오류')
    for q in presets:
        if (not isinstance(q,dict) or not isinstance(q.get('name'),str) or not 0<len(q['name'])<=30
                or not isinstance(q.get('off',[]),list) or len(q.get('off',[]))>10000):
            raise ValueError('프리셋 오류')
        run_scope.validate(q.get('run_scope'))
    ids=set()
    converted=0
    def number(v,lo,hi):
        if not isinstance(v,(int,float)) or not math.isfinite(v) or not lo<=v<=hi: raise ValueError('숫자 설정 범위 오류')
    def visit(items,depth=0,loops=0):
        nonlocal converted
        if depth>24: raise ValueError('중첩이 너무 깊어요 (최대 24).')
        if not isinstance(items,list): raise ValueError('단계 목록 오류')
        for s in items:
            for key,value in step(s['kind']).items():s.setdefault(key,value)
            if s['kind'] not in KINDS or s['id'] in ids: raise ValueError('단계 종류 또는 ID 오류')
            if depth and 'then' in s: raise ValueError('다른 줄로 잇기는 줄의 시작 단계에만 둘 수 있어요.')
            ids.add(s['id'])
            if len(ids)>10000: raise ValueError('단계가 너무 많아요.')
            if 'wait_forever' in s and type(s['wait_forever']) is not bool:
                raise ValueError('기다림 설정 오류')
            if type(s.get('advance_on_next',False)) is not bool:
                raise ValueError('다음 이미지 이동 설정 오류')
            repeat=s.get('repeat_while_visible',False)
            if type(repeat) is not bool or (repeat and s['kind']!='image'):
                raise ValueError('이미지 반복 설정 오류')
            if ready and repeat and s['enabled'] and not any(child.get('enabled',True) for child in s['children']) and s.get('image_action')!='click':
                raise ValueError('‘보이는 동안 반복’을 켠 이미지 안에 실행할 단계를 넣어 주세요.')
            # Legacy recordings already store a representative image in 'image'.
            moving=s.pop('moving',False)
            variants=s.pop('variants',[])
            s.pop('motion_feature',None)
            converted+=int(bool(moving or variants))
            number(s.get('before',0),0,3600)
            number(s['threshold'],.01,1); number(s['timeout'],.1,3600)
            number(s['stable'],1,100); number(s['seconds'],0,3600); number(s['count'],1,100000)
            if int(s['count'])!=s['count'] or int(s['stable'])!=s['stable']: raise ValueError('횟수는 정수예요.')
            if not s['scales'] or len(s['scales'])>25: raise ValueError('배율 설정 오류')
            for v in s['scales']: number(v,.2,4)
            if s['failure'] not in FAILURES: raise ValueError('실패 처리 오류')
            if type(s.get('fail_retries',1)) is not int or not 1<=s.get('fail_retries',1)<=10: raise ValueError('실패 때 다시 하기는 1~10회예요.')
            if not isinstance(s.get('fail_target',''),str): raise ValueError('실패 때 갈 단계 오류')
            if s['failure']=='goto' and s.get('fail_target')==s['id']: raise ValueError(s['name']+': 실패 때 자기 자신으로는 갈 수 없어요.')
            if s['watch_timing'] not in LOOP_TIMINGS or s['watch_apply'] not in ('action','group') or s['watch_action'] not in ('break','continue','stop'): raise ValueError('감시 설정 오류')
            if s['kind']=='area':
                import scene_steps; scene_steps.validate_area(s)
            if s['kind']=='snap':
                import scene_steps; scene_steps.validate_snap(s,p['images'],ready and s['enabled'])
            if 'keys_to' in s:                 # a node that begins by keyboard
                reason=key_node.wrong(s) or (key_node.missing(s) if ready and s['enabled'] else '')
                if reason: raise ValueError(reason)
            if s['kind']=='loop':
                end=s.get('end','count')
                if end not in LOOP_ENDS: raise ValueError('반복 끝내기 설정 오류')
                number(s.get('end_seconds',60.),.1,7*86400)
                number(s.get('max_seconds',0.),0,7*86400)
                if type(s.get('max_rounds',0)) is not int or not 0<=s.get('max_rounds',0)<=10**7:
                    raise ValueError('최대 반복 횟수 오류')
                if end in ('appear','disappear') and ready and s['enabled'] and s['watch'] not in p['images']:
                    raise ValueError(s['name']+': 끝낼 때 볼 이미지를 고르세요.')
                if end=='combo':
                    import combo
                    group=s.get('end_group') or {}
                    if not isinstance(group,dict): raise ValueError('반복 끝내기 설정 오류')
                    if group.get('conditions'):
                        combo.validate_conditions(group['conditions'],p['images'],group.get('match','all'),
                                                  group.get('min_count',1))
                    elif ready and s['enabled']:       # (an unfinished work is still saved, 12-24)
                        raise ValueError(s['name']+': 끝낼 조건을 정하세요.')
                if ready and s['enabled'] and not any(c.get('enabled',True) for c in s['children']):
                    raise ValueError(s['name']+': 반복 안에 실행할 단계가 없어요.')
            if s.get('roi') is not None:
                if len(s['roi'])!=4: raise ValueError('영역 형식 오류')
                x,y,w,h=s['roi']; number(w,2,30000); number(h,2,30000)
            if len(s['offset'])!=2: raise ValueError('클릭 위치 오류')
            # F5: the click may lie outside the found image (a label found,
            # the button around it clicked): -400 % to 500 % of its size.
            for v in s['offset']: number(v,OFFSET_RANGE[0],OFFSET_RANGE[1])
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
            number(s.get('speed',1.),.1,10)
            if type(s.get('priority',5)) is not int or not 1<=s.get('priority',5)<=9:
                raise ValueError('우선순위는 1~9예요.')
            if s.get('rearm','disappear') not in REARMS: raise ValueError('다시 하는 때 설정 오류')
            number(s.get('rearm_seconds',5.),.1,3600)
            if ready and s['kind'] in ('image','wait','find','condition') and s['enabled'] and s['image'] not in p['images']: raise ValueError(s['name']+': 이미지를 선택하세요.')
            if ready and s['kind']=='click' and not s['source']: raise ValueError('클릭할 인식 단계를 연결하세요.')
            if type(s.get('retry_count',0)) is not int or not 0<=s.get('retry_count',0)<=1000 or (s.get('retry_count') and s['kind']!='image'):
                raise ValueError('다시 찾기는 0~1,000회예요.')
            number(s.get('retry_wait',1.),0,3600)
            if s['watch'] and s['watch'] not in p['images']: raise ValueError('감시 이미지 누락')
            if s['kind']=='combo':
                import combo
                combo.validate_step(s,p['images'])
                if type(s.get('confirm_reads',combo.CONFIRM)) is not int or not 1<=s.get('confirm_reads',combo.CONFIRM)<=10:
                    raise ValueError('조합 확인 횟수 오류')
            elif 'conditions' in s:
                raise ValueError('조합 조건 설정 오류')
            if s['kind'] in ('break','continue') and not loops: raise ValueError('반복 밖에 탈출/다음 반복 단계가 있어요.')
            visit(s['children'],depth+1,loops+(s['kind']=='loop')); visit(s['otherwise'],depth+1,loops)
    validate_schedules(p)
    all_steps = [stage for index in range(tab_count(p)) for stage in tab_steps(p,index)]
    for index in range(tab_count(p)):
        visit(tab_steps(p,index))
        options=p if index==0 else p['tabs'][index-1]
        if type(options.get('board',False)) is not bool: raise ValueError('노드 매크로 설정 오류')
        if options.get('card_failure','stop') not in CARD_FAILURES: raise ValueError('줄 실패 설정 오류')
        row_links(tab_steps(p,index))
        if options.get('board') and any(s['kind'] not in ('image','combo') and not key_node.is_node(s) for s in tab_steps(p,index)):
            raise ValueError('노드는 이미지, 이미지 조건, 키보드로 시작해야 해요.')
    sizes = {}
    for uid,asset in p['images'].items():
        asset.pop('motion_mask',None)
        number(asset.get('dpi',96),48,768)
        size=image_size(asset.get('data'))
        if min(size)<4 or max(size)>8000: raise ValueError('이미지 크기 오류')
        decode_image(asset['data'])
        sizes[uid] = size
        if asset.get('mask') is not None:
            if image_size(asset['mask'])!=size: raise ValueError('마스크 크기 오류')
            kept=np.asarray(decode_mask(asset['mask']))>127
            if kept.mean()<MASK_FLOOR: raise ValueError('남긴 부분이 너무 작아요 (15% 이상).')
        if asset.get('alpha') is not None:
            from image_files import MAX_ALPHA
            if image_size(asset['alpha'])!=size or size[0]*size[1]>MAX_ALPHA: raise ValueError('투명도 크기 오류')
            decode_mask(asset['alpha'])
        if type(asset.get('strict',False)) is not bool: raise ValueError('‘크기와 색이 똑같을 때만’ 설정 오류')
        if asset.get('kind','auto') not in IMAGE_KINDS: raise ValueError('이미지 종류 오류')
        if asset.get('mask_source','manual') not in MASK_SOURCES: raise ValueError('마스크 설정 오류')
        if asset.get('mode','auto') not in CAPTURE_MODES: raise ValueError('인식 방식 오류')
        phrase=asset.get('expected_text','')
        if not isinstance(phrase,str) or len(phrase)>MAX_EXPECTED_TEXT: raise ValueError('기대 문구 오류')
        if asset.get('mode')=='text' and not phrase.strip(): raise ValueError(f"{asset.get('name','이미지')}: 글자만 모드의 기대 문구를 적으세요.")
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

def needs_v2(p):
    """True when a step says something an older version would silently read
    as something else (new condition forms, 'look again')."""
    import combo
    return any(s.get('retry_count') or (s['kind']=='combo' and combo.extended(s))
               for index in range(tab_count(p)) for s in walk(tab_steps(p,index)))

def file_version(path):
    """The version written in a project file, or None."""
    try:
        return json.loads(Path(path).read_text(encoding='utf-8')).get('version')
    except (OSError,ValueError,AttributeError):
        return None

def new_version_path(path):
    """Where a project that now needs version 2 goes, so the version 1 file
    it came from stays as it is."""
    path=Path(path)
    stem=path.name.removesuffix('.json').removesuffix('.imacro')
    n=1
    while True:
        name=f'{stem} (새 조건{"" if n==1 else f" {n}"}).imacro.json'
        if not path.with_name(name).exists():
            return path.with_name(name)
        n+=1

def backups(path):
    """Earlier saved versions of a project, newest first."""
    path=Path(path)
    return [b for b in (path.with_name(f'{path.name}.bak{i}') for i in range(1,BACKUPS+1)) if b.is_file()]

def same_work(path,p):
    """Only what is shown is different, if anything: saving again and again pushed the earlier versions out (12-27)."""
    try:
        old=json.loads(path.read_text(encoding='utf-8'))
        return {k:v for k,v in old.items() if k!='editor_view'}==json.loads(json.dumps({k:v for k,v in p.items() if k!='editor_view'}))
    except (OSError,ValueError,AttributeError):
        return False

def save(p,path,keep=True):
    """Write atomically and keep the previous BACKUPS versions as
    <name>.bak1 (newest) ... <name>.bak3. keep=False: a work that saves itself
    again and again keeps the versions it has (saving.py)."""
    p['version']=2 if needs_v2(p) else 1
    validate(p,ready=False); path=Path(path)
    text=json.dumps(p,ensure_ascii=False,indent=2)

    present=path.with_name(f'{path.name}.bak.tmp')
    def copy_present():
        if not keep or not path.is_file() or same_work(path,p):
            return
        try:
            import shutil
            durable.remove(present)
            shutil.copyfile(path,present)   # not its 'read only': the copy left by a refused save blocked every later one (12-27)
            when=path.stat()
            os.utime(present,ns=(when.st_atime_ns,when.st_mtime_ns))
        except OSError:                 # (half a copy on a full disk is none)
            durable.remove(present)
    def turn_backups():
        try:
            if not present.is_file():
                return
            for i in range(BACKUPS,1,-1):
                older=path.with_name(f'{path.name}.bak{i-1}')
                if older.is_file():
                    durable.over(older,path.with_name(f'{path.name}.bak{i}'))
            durable.over(present,path.with_name(f'{path.name}.bak1'))
        except OSError:
            durable.remove(present)  # a backup that cannot be written never blocks saving
    import durable
    # The backups turn only when the new data has the file's name: a save that
    # cannot write or swap loses none (T72, T73; T132: a file held by another program).
    try: durable.write_text(path,text,before_swap=copy_present,after_swap=turn_backups)
    except BaseException:
        durable.remove(present)
        raise

def load(path,*,on_legacy_motion=None):
    path=Path(path)
    if path.stat().st_size>MAX_PROJECT_BYTES:
        raise ValueError('작업 파일이 너무 커요.')
    p=json.loads(path.read_text(encoding='utf-8'))
    p=validate(p,ready=False,on_legacy_motion=on_legacy_motion)
    if p['version']==1 and needs_v2(p):
        raise ValueError('이 파일의 조건을 읽을 수 없어요. 만든 버전으로 다시 저장하세요.')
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


def first_input_of(steps,on_break=False):
    """12-22: what the first input of these steps is (see Runner.first_after):
    True a positioned input, False a key / text / scroll / hold or an unknown
    flow, None no input at all. on_break: what a 'break' of the loop these
    steps are in leads to (12-23: the first input after that loop, known to
    the runner; False when not known)."""
    for s in steps:
        if not s['enabled']: continue
        k=s['kind']
        if k in ('click','point','drag'): return True
        if k=='image':
            if s['image_action']=='click': return True
            got={first_input_of(s['children'],on_break),first_input_of(s['otherwise'],on_break)}
        elif k=='record':
            # T92 P1-3: moves first, then a press at a place: positioned. A
            # key or scroll before any press goes wherever the focus is.
            for e in s.get('events') or ():
                if e.get('type')=='move': continue
                return e.get('type')=='mouse' and bool(e.get('down')) and 'x' in e and 'y' in e and not e.get('anchor')
            return False
        elif k=='break': return on_break
        elif k in ('key','hold','text','scroll','continue','stop'): return False
        elif k in ('condition','combo','area','value_if'):
            got={first_input_of(s['children'],on_break),first_input_of(s['otherwise'],on_break)}
        elif k=='loop':
            got={first_input_of(s['children'])}     # a break in there is that loop's own
        else:
            continue        # delay, wait, find, value_set, snap: no input
        if False in got: return False
        if got=={True}: return True
        if got!={None}: return False
    return None

def scoped(s):
    return (s['roi'] is not None or bool(s.get('window_scope') and s.get('window'))
            or bool(s.get('monitor')))


ROW_DEPTH=8      # rows followed one after another in one path (v68)
SIZE_DRIFT,SIZE_PROOF=.12,.97   # v68 look-alikes: see SearchMixin.same_size
SEARCHES=dict(now=0,most=0,lock=threading.Lock())   # v68: image searches at once (measured, see probe)

def row_links(steps):
    """v68: 'then' joins the end of a row to the start of another row of the
    same tab. {row id: next row id}; ValueError for a missing row, a line to
    itself or a circle."""
    tops={s['id'] for s in steps}
    keys={s['id'] for s in steps if key_node.is_node(s)}
    links={}
    for s in steps:
        if 'then' not in s: continue
        if s['id'] in keys or s['then'] in keys: raise ValueError('키보드 노드는 다른 노드와 이을 수 없어요.')
        if not isinstance(s['then'],str) or s['then'] not in tops: raise ValueError(s.get('name','')+': 이어지는 줄이 없어요.')
        if s['then']==s['id']: raise ValueError(s.get('name','')+': 자기 줄로는 이을 수 없어요.')
        links[s['id']]=s['then']
    for start in links:
        seen,at={start},links[start]
        while at in links:
            if at in seen: raise ValueError('줄 연결이 원을 이뤄요 (끝없이 반복됨).')
            seen.add(at); at=links[at]
        if len(seen)>ROW_DEPTH: raise ValueError(f'줄 연결은 {ROW_DEPTH}줄까지 이어 갈 수 있어요.')
    return links

def public_failure(status):
    """What the release build tells the user. Internal recognition reasons
    (color, glyph, candidate counts, similarity) stay out of the interface."""
    if status=='capture_error':
        return '화면을 읽을 수 없어요'
    if status=='ambiguous':
        return AMBIGUOUS_TEXT
    return '이미지를 찾지 못했어요'

# v68 (P0): the same picture in several places and nothing to tell them apart.
AMBIGUOUS_TEXT='대상이 여러 개예요. 찾을 범위를 지정하세요'
# v69 (fix 2): a condition that could not tell; neither its steps nor 'otherwise' run.
UNDECIDED_TEXT='닮은 그림이 있어 조건을 확인하지 못했어요. 찾을 범위를 지정하세요'
# Results that do not prove a picture absent: the best candidate was refused
# as a look-alike, or the search did not finish on that screen.
UNPROVEN_CODES={'rival','moved','stale_frame','budget','quick_done','heavy_pending','text_unread','other_word',
                'pending','capture','flat_screen','too_big','too_small'}

# Halt, InputTargetChanged, Flow, ImageLeft and LeftBeforeInput live in
# automation_errors (imported at the top) so that desktop, combo_watch and the
# rest can raise them without importing the engine (T83: that import made 12
# modules one import cycle). core.Halt is the same class as before.

from core_search import SearchMixin
from core_input import InputMixin
from core_wait import WaitMixin


class Runner(SearchMixin,InputMixin,WaitMixin,Workflow):
    capture_error = CaptureError
    manual = False         # v69: this node has its own mouse (node_mouse), the user keeps the real one
    lane = None            # v69: the gate of the window it works in (input_gate.WindowGates)
    lane_depth = 0
    mouse_tag = ''         # v69: before the row number on its mouse, with several tabs
    may_yield = False      # 12-22: only a watch board's card gives way while it waits
    def __init__(self,p,emit,capture=None,output=None,*,editor_at=None,
                 shared_capture=None,input_gate=None,validated=False,manual=False):
        self.p=copy.deepcopy(p if validated else validate(p)); self.emit=emit
        from desktop import capture_runtime
        self.native_capture=capture is None
        self.capture_source=capture or capture_runtime
        self.runtime_capture=self.screen_reader=None
        self.shared_capture=shared_capture
        self.input_gate=input_gate
        self.visible_repeat_depth=0
        self.proof_first=set()       # steps whose one look needed PROOF_BUDGET (poll_image)
        self.manual=bool(manual) and output is None
        self.output=output; self.cancel=threading.Event(); self.paused=threading.Event()
        self.editor_at=editor_at
        self.results={}; self.watches=[]; self.last_watch=0; self.held_keys=set(); self.paused_time=0
        self.image_sizes={}      # v68: (image, monitor) -> size found for sure (shared by a board's cards)
        self.pause_lock=threading.Lock(); self.pause_began=None; self.pause_waiters=0   # one pause clock for every thread (F7)
        self.fail_tries={}; self.fail_jumps=0; self.fail_jump_at=float('-inf'); self.step_sent=False; self.sent_inputs=0
        self.probe_cache=threading.local()
        self.recovery_thread=None
        self.recovery_rest=0.
        # One long-lived worker for the background precise search, so its
        # per-thread caches (results, changed tiles) survive between passes.
        self.recovery_pool=None
        # Incremented after every input sent: results from before it are stale.
        self.epoch=0
        # (epoch, paused time, card, check, other tabs' inputs) until a card's first input
        self.first_input=None
        self.learn_lock=threading.Lock()
        self.learn_serial=0
        self.heavy_at={}
        self.still_since={}
        self.learned={}
        self.scale_memory={}   # F01: image name -> size it was last found at
        self.pressed=[]
        self.values={}; self.values_lock=threading.Lock()
        self.layout=None
        self.ui_finder=None
        self.scope_override=set()
        self.scope_notes=set()
        self.wide_at={}
        self.last_frame=None
        self.route_frame = None
        self.continuous=self.p.get('workflow_repeats',1)==0
        self.speed=float(self.p.get('run_speed',1.))   # P1-03
        self.templates={k:model_for(v) for k,v in p['images'].items()}
        self.init_flow()
        if (self.native_capture or self.manual) and self.output is None:
            self.input=self.new_input('1')
        self.has_legacy_live_watch=any(s['kind']=='loop' and s['watch'] and s['watch_timing']=='during' and s.get('end','count') in ('count','appear')
                                       for s in walk(self.p['steps']))

    def new_input(self,label):
        """The real mouse and keyboard, or this node's own mouse (수동)."""
        if self.manual:
            from node_mouse import NodeMouse
            emit=self.emit
            return NodeMouse(self.mouse_tag+label,lambda at:emit('mouse',at))
        from desktop import Input
        return Input()

    reach=None      # 12-27: the user's hand on its way to 일시정지 or 정지 (input_gate.Reach)
    def reached(self):
        """The real mouse is about to press a button of this run: no input comes in between (not within a gesture)."""
        return (self.reach is not None and not self.manual and not self.pressed and not self.held_keys
                and not getattr(self,'atomic',0) and not getattr(self,'gesture_held',None) and self.reach.here())

    def check(self,monitor=True):
        if self.cancel.is_set(): raise Halt()
        if self.paused.is_set() or self.reached():
            # Several threads (board, input, flow) can wait in the same pause. The pause is
            # counted once (F7): each waiter, as it leaves, adds the time since the pause
            # was last counted, so the one leaving first already sees it (check_first).
            with self.pause_lock:
                if self.pause_waiters==0: self.pause_began=time.monotonic()
                self.pause_waiters+=1
            try:
                # Nothing stays pressed while paused; it is pressed again on resume.
                held=self.suspend_inputs()
                while self.paused.is_set() or self.reached():
                    if self.cancel.wait(.05): raise Halt()
                self.resume_inputs(held)
            finally:
                with self.pause_lock:
                    self.pause_waiters-=1
                    now=time.monotonic()
                    if self.pause_began is not None and now>self.pause_began:
                        self.paused_time+=now-self.pause_began
                        self.pause_began=now
                    if self.pause_waiters==0: self.pause_began=None
        if monitor and self.watch_thread is None:
            self.observe_routes()
        for w in self.watches:
            if w.get('deadline') is not None and not w.get('force') and self.loop_over(w):
                w['force']='break'          # P0-02: time limit, checked between any two steps
        now=time.monotonic()
        if monitor and now-self.last_watch>.15:
            self.last_watch=now
            for w in list(self.watches):
                cond=w.get('cond','appear' if w['s']['watch'] else None)
                if not cond or w['s']['watch_timing']!='during' or w['latched']: continue
                if cond=='appear' and self.watch_thread is not None: continue   # (observe_legacy)
                try:
                    met=self.loop_end_met(w['s'],w)
                except CaptureError:
                    w['hits']=0
                    continue
                w['hits']=w['hits']+1 if met else 0
                if w['hits']>=w['s']['stable']: w['latched']=True
            self.last_watch=time.monotonic()   # counted from the end: a slow search would follow itself
    def may_give_way(self,s):
        """12-22: True when this step only waits (a delay, an image it waits
        for) and the first input after its wait finds its own place again (a
        click on an image, a click at a point, a drag, a recorded path): the
        card may let another one send inputs meanwhile without anything of its
        own going where the other one left the focus. A key, text, scroll or
        held key after the wait (or a flow that cannot be told) keeps the turn."""
        # T92 P0-2: only a watch board's card (CardRun) gives way; a tab's
        # top-level steps run one by one and their next step is not seen here.
        if not self.may_yield or self.visible_repeat_depth:
            return False
        k=s['kind']
        if k=='image':
            if s['image_action']=='click':
                # found: its click comes first; not found: its otherwise, or what follows (T92 P1-4)
                other=first_input_of(s['otherwise'],self.break_leads_to())
                return other is True or (other is None and self.first_after() is True)
            return self.first_after(s['children'],s['otherwise']) is True
        if k in ('condition','combo','area','value_if'):
            return self.first_after(s['children'],s['otherwise']) is True
        if k in ('delay','wait','find'):
            return self.first_after() is True
        return False
    def round_may_give_way(self,s):
        """Between two rounds of a loop: tabs always let a waiting tab go
        (12-22). A board's cards only when the next round and the loop's end
        both go on with an input that finds its place: the complex 20-node
        check saw a loop end right after the boundary and its key go to the
        window another card had just clicked (T92+)."""
        if not self.may_yield:
            return True
        after=self.first_after()
        return first_input_of(s['children'],after) is not False and after is True
    def first_after(self,*branches):
        """The first input after the current step: True (finds its place),
        False (goes to the focus or pointer, or cannot be told), None (none)."""
        frames=self.__dict__.get('frames',[])
        memo={}
        if branches:
            on_break=self._break_target(frames,memo)
            got={first_input_of(b,on_break) for b in branches}
            if None in got:
                # a branch without an input goes on with what follows (12-23;
                # it counted as 'cannot be told' before)
                got=(got-{None})|{self.continue_from(frames,memo)}
            if False in got: return False
            return True
        return self.continue_from(frames,memo)
    def break_leads_to(self,frames=None):
        """12-23 (P0-07, complex 20-node): a 'break' goes on after its loop.
        It counted as an unknown flow, so a card waiting inside a loop that
        may break kept the input turn for every round (N04: 8 rounds, 8.8 s
        median, all 19 other cards waiting) even where both the next round
        and the loop's end begin with a click that finds its place."""
        frames=self.__dict__.get('frames',[]) if frames is None else frames
        return self._break_target(frames,{})
    def _break_target(self,frames,memo):
        for j in range(len(frames)-1,-1,-1):
            if frames[j][2]:
                return self.continue_from(frames[:j],memo)
        return False      # no loop around it: cannot be told
    def continue_from(self,frames,memo=None):
        """The first input when the innermost of these frames goes on;
        memo: results per frame depth, within one question (T103)."""
        memo={} if memo is None else memo
        if len(frames) in memo: return memo[len(frames)]
        result=True       # the card ends: its turn ends with it
        for i in range(len(frames)-1,-1,-1):
            items,at,is_loop=frames[i]
            on_break=self._break_target(frames[:i+1],memo)
            got=first_input_of(items[at:],on_break)
            if is_loop and got is not False and on_break is False:
                # T103: a loop may end between any two steps (its time, a
                # watch, its last round): what follows it must find its place
                # too (on_break is just that for a loop's own frame).
                result=False; break
            if got is not None: result=got; break
            if is_loop:
                # another round (its first input) or the loop ends (what
                # follows it): both must find their place (T92 P1-4)
                if first_input_of(items,on_break) is False: result=False; break
        memo[len(frames)]=result
        return result
    def sleep(self,seconds,monitor=True):
        left=seconds
        while left>0:
            if getattr(self,'yield_ok',False):
                self.give_way()      # each slice: a card that starts waiting meanwhile goes too
            self.check(monitor)
            if monitor:
                self.commit_route()
            start=time.monotonic()
            self.cancel.wait(min(.03,left))
            left-=time.monotonic()-start
    def execute(self,items):
        frames=self.__dict__.setdefault('frames',[])
        frame=[items,0,self.__dict__.pop('entering_loop',False)]
        frames.append(frame)
        try:
            self._execute(items,frame)
        finally:
            frames.pop()
            self.yield_ok=False
    def _execute(self,items,frame):
        at=0
        while at<len(items):
            s=items[at]; at+=1; frame[1]=at
            self.check(); self.boundary()
            if not s['enabled']: continue
            self.last_wait_event=None; sent_before=getattr(self,'sent_inputs',0)
            self.emit('active',s['id']); k=s['kind']
            # 12-22: may this step's wait give the input turn away (give_way)?
            self.yield_ok=self.may_give_way(s)
            try:
                self.sleep(self.paced(s.get('before',0)))
                self.in_action=k in ('record','point','drag','key','hold','text','scroll','click')
                if k in ('image','wait','find','condition'):
                    # v69 (repeat): what it found in an earlier round is no
                    # answer to this one. A search that failed and was skipped
                    # left it there, and the click after it went to that place.
                    self.results.pop(s['id'],None)
                    r=self.wait_image(s)
                    for again in range(s.get('retry_count',0) if k=='image' else 0):
                        # Only a finished search that found nothing comes here
                        # (an undecided one raised), and nothing was sent yet.
                        if r['found']: break
                        self.emit('log',f'{s["name"]} · 다시 찾기 {again+1}/{s["retry_count"]}')
                        self.sleep(self.paced(s.get('retry_wait',1.)))
                        r=self.wait_image(s)
                    self.results[s['id']]=(s,r)
                    self.yield_ok=False
                    if self.first_input is not None and r['found'] and self.first_input[2]!=s['id']:
                        self.first_input=None      # a newer screen was recognised since
                    if r['found']:
                        label='대상 후보 발견' if k=='image' else '인식 완료'
                        self.emit('seen',s['id'])
                        self.emit('log',f'{s["name"]} · {label} · {r.get("scale",1):.0%} · 위치 {r.get("point")}')
                    if k=='image':
                        if r['found']:
                            self.act_on_image(s,r)
                        elif s['otherwise']:self.run_otherwise(s,r)
                        else:
                            scope = ('모든 모니터' if not scoped(s) and self.p.get('run_scope') is None else
                                     '움직일 곳' if not scoped(s) else
                                     '대상 창' if s.get('window_scope') and s.get('window') else '지정 영역')
                            raise TimeoutError(f'{public_failure(r.get("status"))} · {scope}')
                    elif k=='condition':
                        # v69 (fix 2): 'otherwise' only on a proven absence.
                        if not r['found']:
                            r=self.settle_rival(s,r)
                            # T105 B2: a picture confirmed only at its refused
                            # place answers the condition; it is no click
                            # source (the whole screen was not searched again).
                            self.results[s['id']]=(s,dict(r,found=False,status='not_found',code='rival')
                                                   if r.get('known_look') else r)
                        if r['found']: self.execute(s['children'])
                        elif s['otherwise']: self.run_otherwise(s,r)
                        elif not self.absent_proven(s,r):
                            # nothing to run either way (T104 #3): noted, the run goes on
                            self.emit('log',f'{s["name"]} · 조건을 확인하지 못함 · 아닐 때 단계 없음')
                    elif not r['found']: raise RuntimeError(public_failure(r.get('status')))
                elif k=='click':
                    source=self.results.get(s['source'])
                    if not source or not source[1]['found']:
                        raise RuntimeError('클릭할 인식 결과가 없어요.')
                    image,found=source
                    retry=self.retry_image_click(image)
                    if s.get('configured_target') or self.input_gate:
                        self.click_detected_image(image,found,s,retry=retry)
                    else:
                        point,_=self.locate_click(image,found,s,retry)
                        self.send('click',*point,revalidate=lambda:self.locate_click(image,found,s,retry)[0])
                elif k=='point': self.send('configured_click',s['x'],s['y'],s['button'],s['clicks'],s['interval'])
                elif k=='drag': self.send('drag',s['x'],s['y'],s['x2'],s['y2'],max(.1,s['seconds']))
                elif k=='key': self.send('key',s['key'])
                elif k=='hold':self.send('hold',s['key'],s['seconds'])
                elif k=='text':self.send('text',s['text'])
                elif k=='scroll':self.send('scroll',s['scroll'])
                elif k=='delay':
                    if s['seconds']>0: self.time_given()
                    self.give_way()
                    self.sleep(self.paced(s['seconds']))
                    if self.screen_reader is not None and s['seconds']>0:
                        self.screen_reader.forget()
                elif k=='value_set':
                    name=s['var'].strip()
                    with self.values_lock:      # cards of a board run at once (T92)
                        old=self.values.get(name,0)
                        self.values[name]=s['amount'] if s['op']=='set' else old+s['amount']
                    self.emit('log',f'{name} = {self.values[name]}')
                elif k=='value_if':
                    name=s['var'].strip()
                    holds=value_holds(self.values.get(name,0),s['test'],s['amount'])
                    self.emit('log',f'{name} {self.values.get(name,0)} · {s["amount"]} {VALUE_TESTS[s["test"]]} · {"맞음" if holds else "아님"}')
                    self.execute(s['children'] if holds else s['otherwise'])
                elif k=='record':
                    if self.replay_events(s['events'],s['id'],s.get('speed',1.)) is False:
                        self.in_action=False
                        self.emit('step_skipped',s['id'])
                        self.boundary()
                        continue
                elif k=='loop': self.loop(s)
                elif k=='combo':
                    import combo_watch
                    combo_watch.wait_combo(self,s)
                elif k=='area':
                    import scene_steps
                    scene_steps.wait_area(self,s)
                elif k=='snap':
                    import scene_steps
                    scene_steps.snap(self,s)
                elif k in ('break','continue'): raise Flow(k)
                elif k=='stop':
                    self.emit('log',s['name']+' · 작업 순서에서 정지 요청')
                    raise Halt()
                self.in_action=False
                self.yield_ok=False
                self.emit('step_done',s['id'])
                self.fail_tries.pop(s['id'],None)
                self.emit('log',s['name']+' · 완료'); self.boundary()
            except (Halt,Flow,Jump,ImageLeft,OutOfScope,FailGoto):
                # OutOfScope (P0-01) stops the run whatever the step's failure setting says.
                self.in_action=False; self.yield_ok=False
                raise
            except Exception as e:
                self.in_action=False; self.yield_ok=False
                self.failed_step=s['id']; self.failed_error=e
                said=report(f'{s["name"]} 단계 ({k})',e)
                self.step_sent=getattr(self,'sent_inputs',0)!=sent_before
                self.emit('step_error',(s['id'],said))
                self.emit('log',s['name']+' · 오류: '+said)
                again=self.on_failure(s,items,said)
                if again is not None: at=again
            else:
                # Outside the row's try (T10): a failure of the linked row is
                # handled by that row's own failure setting, not this one's.
                if s.get('then'): self.follow_row(s)
    def follow_row(self,s):
        """v68: the line from the end of this row to the start of another:
        that row runs next as part of this path (its image is looked for,
        then its steps). Only from a row's start step; a row that is off is
        passed by."""
        steps=self.p.get('steps',())
        if not any(t is s for t in steps): return
        target=next((t for t in steps if t['id']==s['then']),None)
        if target is None or not target['enabled']: return
        depth=getattr(self,'row_depth',0)
        if depth>=ROW_DEPTH: raise SafetyStop('줄 연결이 너무 깊어요 (순환 방지)')
        self.emit('transition',(s['id'],target['id']))
        self.emit('log',f'{s["name"]} → {target["name"]} · 다음 줄로 이어서 실행')
        self.row_depth=depth+1
        try: self.execute([target])
        finally: self.row_depth=depth
    def on_failure(self,s,items,said):
        """P1-07: what a failed step does. Returns the index to go on from
        (None: the next step). A step that already sent input is never
        repeated (stop instead): a second press could land twice."""
        how=s['failure']
        if how=='skip': return None
        if how=='pause':
            self.emit('log',s['name']+' · 실패해서 일시정지 · 계속하면 다음 단계부터')
            self.emit('fail_pause',s['id']); self.paused.set(); self.check(); return None
        if how=='retry':
            tries=self.fail_tries.get(s['id'],0)
            if self.step_sent:
                self.emit('log',s['name']+' · 이미 입력을 보내 다시 하지 않고 멈춤'); raise SafetyStop(said)
            if tries>=s.get('fail_retries',1):
                # v69 (repeat): the next round has its retries again (a step
                # that failed once inside a skipped node never retried after).
                self.fail_tries.pop(s['id'],None)
                raise self.step_failed(said)
            self.fail_tries[s['id']]=tries+1
            self.emit('log',f'{s["name"]} · 실패해서 다시 {tries+1}/{s.get("fail_retries",1)}')
            return items.index(s)
        if how=='goto':
            target=next((i for i,c in enumerate(items) if c['id']==s.get('fail_target')),None)
            top=s.get('fail_target') in getattr(self,'index',{})
            if target is None and not top: raise self.step_failed(said+' · 실패 때 갈 단계가 없음')
            now=time.monotonic()
            if now-self.fail_jump_at>JUMP_WINDOW: self.fail_jumps=0
            self.fail_jumps+=1
            if self.fail_jumps>JUMP_CAP: raise SafetyStop(f'실패 때 이동이 {JUMP_CAP}번을 넘어 멈춤 (순환 방지)')
            if now-self.fail_jump_at<JUMP_GAP: self.sleep(JUMP_GAP-(now-self.fail_jump_at))
            self.fail_jump_at=time.monotonic()
            if target is None:
                self.emit('log',s['name']+' · 실패해서 다른 단계로 이동'); raise FailGoto(s['fail_target'])
            self.emit('log',f'{s["name"]} · 실패해서 {items[target]["name"]}{after(items[target]["name"],"으로","로")} 이동')
            return target
        raise self.step_failed(said)
    def step_failed(self,said):
        """The error a failed step ends with: a safety stop when what failed
        was a safety check (the pointer, the input target, the input device,
        the screen), else a plain error."""
        if isinstance(getattr(self,'failed_error',None),SAFETY_ERRORS): return SafetyStop(said)
        return RuntimeError(said)
    def act_on_image(self,s,r):
        """The card's actions. An image that left before the first input
        (while paused, or by another tab's input) is waited for again."""
        guarded=self.first_input is None
        if s['image_action']=='click' or not self.lane_depth:
            self.enter_window_at(r.get('point'))      # v69: its window's line, before the checks
        if guarded:
            # Recorded before the bundle waits for its turn (T66): another
            # tab's input meanwhile makes the first input check again.
            self.guard_first(s['id'],lambda:self.confirm_target(s,r) is not None)
        with self.input_bundle():
            self._act_on_image(s,r,guarded)
    def _act_on_image(self,s,r,guarded):
        first,lost_at=True,None
        while True:
            if guarded and not first:
                found=r
                self.guard_first(s['id'],lambda:self.confirm_target(s,found) is not None)
            first=lost=False
            sent=getattr(self,'sent_inputs',0)
            try:
                left=self.execute_image_actions(s,r)
            except LeftAtClick as error:
                if error.image_id!=s['id']: raise
                lost_at=lost_at or time.monotonic()-self.paused_time
                self.may_look_again(s,sent,lost_at)
                left=lost=True
            finally:
                if guarded: self.first_input=None
            if not left or not (guarded or lost):
                return
            self.emit('log',f'{s["name"]} · 입력 전에 사라져 다시 찾아요')
            kept,self.yield_ok=getattr(self,'yield_ok',False),lost or getattr(self,'yield_ok',False)
            try: r=self.wait_image(s)         # (a click is confirmed again: others may send meanwhile)
            finally: self.yield_ok=kept
            self.results[s['id']]=(s,r)
            if not r['found']:
                if s['otherwise']:
                    self.run_otherwise(s,r)
                    return
                raise TimeoutError(public_failure(r.get('status')))

    def may_look_again(self,s,sent,since):
        """A picture that left at its click is looked for again within the step's own time, if nothing was sent for it."""
        endless=repeat_waits_for_image(s,self.continuous) or (s['image_mode']=='wait' and s.get('wait_forever',False))
        if getattr(self,'sent_inputs',0)!=sent or not endless and (
                s['image_mode']!='wait' or time.monotonic()-self.paused_time-since>=s['timeout']):       # (a pause is no waiting)
            raise RuntimeError('클릭 직전 이미지가 사라졌어요.')

    def run_otherwise(self,s,r):
        """v69 (fix 2): a step's 'otherwise' runs only on a proven absence;
        undecided sends nothing (T104 #4: image steps as conditions)."""
        if self.absent_proven(s,r):
            self.execute(s['otherwise'])
            return
        self.emit('log',f'{s["name"]} · 확인하지 못해 아닐 때 단계를 실행하지 않음')
        raise RuntimeError(UNDECIDED_TEXT)
    def loop(self,s):
        """P0-02: one repeat group. It ends after its count, never (until
        stopped), after a time, or when its end condition is met: the watch
        image appears or is gone, or its conditions hold (end_group). The
        condition is checked before each round, after each round or between
        any two steps ('during', independent of the steps' own actions).
        max_rounds / max_seconds guard every kind except 'count'."""
        if 'keys_to' in s and self.output is None:
            raise RuntimeError('키보드 노드는 노드 매크로에서만 실행할 수 있어요.')     # its window is only known there
        end=s.get('end','count')
        if not any(c.get('enabled',True) for c in s['children']):
            raise RuntimeError('반복 안에 실행할 단계가 없어요.')
        cond=end if end in ('appear','disappear','combo') else ('appear' if s['watch'] else None)
        timing=s.get('watch_timing','during')
        rounds=s['count'] if end=='count' else (s.get('max_rounds',0) or None)
        seconds=[v for v in (s.get('max_seconds',0),s.get('end_seconds',60.) if end=='time' else 0) if v]
        w=dict(s=s,hits=0,latched=False,cond=cond if timing=='during' else None,force=None,
               started=time.monotonic(),paused=self.paused_time,deadline=min(seconds) if seconds else None)
        with self.route_lock:
            self.watches.append(w)
        self.last_watch=0
        outer=getattr(self,'round_sent',0)
        try:
            i=0
            while rounds is None or i<rounds:
                if self.loop_over(w):
                    self.emit('log',s['name']+(' · 정한 시간이 지나 반복을 끝냄' if end=='time' else ' · 최대 시간에 닿아 반복을 끝냄'))
                    break
                if cond and timing=='before': self.settle_after_input()
                if cond and timing=='before' and self.loop_end_met(s,w):
                    if s['watch_action']=='stop':
                        self.emit('log',s['name']+' · 끝낼 조건이 충족되어 정지'); raise Halt()
                    self.emit('log',s['name']+' · 시작 전에 끝낼 조건이 충족됨')
                    break
                if i and cond and timing=='during' and s['watch_action']!='continue' and self.shown_end(s,w):
                    if s['watch_action']=='stop':
                        self.emit('log',s['name']+' · 끝낼 조건이 충족되어 정지'); raise Halt()
                    break
                if i and self.round_may_give_way(s):
                    self.bundle_boundary()   # a safe boundary among tabs (12-22)
                i+=1
                if i>1: self.round_sent=self.sent_inputs     # (combo_watch.reached_again)
                self.emit('iteration',(s['id'],i,rounds or 0))
                self.emit('log',s['name']+(f' · {i}/{rounds}회' if rounds else f' · {i}회째'))
                try:
                    self.entering_loop=True
                    self.execute(s['children'])
                    if cond and timing=='after':
                        self.settle_after_input()
                        while True:
                            try:
                                w['latched']=bool(self.loop_end_met(s,w))
                                break
                            except CaptureError as error:
                                if not self.continuous:
                                    raise
                                self.report_wait(s['id'],0,'capture_error',public_message(error))
                                self.sleep(.10)
                    if w['latched'] or w['force']:
                        raise Flow(w['force'] or s['watch_action'],s['id'])
                except Flow as f:
                    if f.action=='stop':
                        self.emit('log',s['name']+' · 감시 조건이 충족되어 정지')
                        raise Halt()
                    if f.owner and f.owner!=s['id']: raise
                    if f.action=='break': break
                    with self.route_lock:
                        w['latched']=False; w['hits']=0
            else:
                if rounds and end!='count':
                    self.emit('log',s['name']+f' · 최대 {rounds}회에 닿아 반복을 끝냄')
        finally:
            self.round_sent=outer
            with self.route_lock:
                self.watches.remove(w)
    def paced(self,seconds):
        """P1-03: a wait the user set, at the run's speed (1.5x: 3 s -> 2 s)."""
        return seconds/self.speed
    def set_speed(self,speed):
        """Changed while running: the next wait uses it; the project keeps its own."""
        if not .5<=float(speed)<=1.5: raise ValueError('전체 속도는 0.5~1.5배속이에요.')
        self.speed=float(speed)
    def loop_elapsed(self,w):
        return time.monotonic()-w['started']-(self.paused_time-w['paused'])
    def loop_over(self,w):
        return w['deadline'] is not None and self.loop_elapsed(w)>=w['deadline']
    def shown_end(self,s,w):
        """Did this round's own input bring the end? Looked at before the next round acts:
        the checks between steps run beside it, and a quick round clicked on past the end
        (12-27: '다음' pressed 15 times where 4 lead to '완료')."""
        at=getattr(self,'input_at',None)
        if w['latched'] or at is None or at<=w.get('looked',w['started']): return w['latched']
        self.settle_after_input()
        w['looked']=time.monotonic()
        try: return bool(self.loop_end_met(s,w))
        except CaptureError: return False
    def loop_end_met(self,s,w):
        """True when the group's end condition holds on a fresh read. An
        undecided search ('hold') is never taken for 'gone'."""
        cond=w.get('cond_kind') or (s.get('end') if s.get('end') in ('appear','disappear','combo') else 'appear')
        if cond in ('appear','disappear'):
            if cond=='appear':
                return bool(self.probe(s,s['watch'])['found'])
            import combo
            r=self.probe(s,s['watch'],budget=PROOF_BUDGET if s['id'] in self.proof_first else 1)
            if combo.observe(r)=='hold' and r.get('code')=='budget' and s['id'] not in self.proof_first:
                # 12-24: a screen full of like shapes; a thorough look, as a condition's.
                self.proof_first.add(s['id'])
                r=self.probe(s,s['watch'],budget=PROOF_BUDGET)
            return combo.observe(r)=='absent'
        import combo_watch
        watch=w.get('combo')
        if watch is None:
            group=dict(step('combo'),**{k:v for k,v in s.get('end_group',{}).items()},id=s['id']+':end',name=s['name'])
            watch=w['combo']=combo_watch.ComboWatch(self,group)
        frame=combo_watch._desktop(self) if self.native_capture else self.capture(self.area(watch.group))
        ev=watch.evaluate(frame,object())
        self.emit('combo',(s['id'],ev['observed'],ev['verdict']))
        return ev['verdict']=='true'
    def run(self):
        from run_speed import FullSpeed
        with FullSpeed():
            self._run()
    def _run(self):
        try:
            if self.native_capture:
                threading.Thread(target=self.prepare_large,daemon=True,name='Image Macro prepare').start()
            self.execute_workflow()
            self.emit('state','완료')
        except Halt: self.emit('state','정지됨')
        except Exception as e: self.emit('log',report('실행',e)); self.emit('state','오류')
        finally:
            self.watch_stop.set()
            if getattr(self,'scene_captures',None):
                import scene_steps
                scene_steps.close(self)
            if self.watch_thread:
                self.watch_thread.join(.20)
            if self.recovery_thread:
                try:
                    self.recovery_thread.result(.20)
                except Exception:
                    pass
            if self.recovery_pool is not None:
                self.recovery_pool.shutdown(wait=False,cancel_futures=True)
            try:
                for name in ('screen_reader','runtime_capture'):
                    if getattr(self,name) is not None:
                        getattr(self,name).close()
                        setattr(self,name,None)
                if self.output is None and hasattr(self,'input'):
                    self.input.release()
            except Exception as error:
                self.emit('log',f'입력 정리 중 오류 · {report("입력 정리",error)}')
            finally:
                diagnostics.flush()
                self.drop_screens()
                self.emit('done',None)

    def drop_screens(self):
        """The run is over: let go of the screens it kept (12-22, T70).

        Callbacks of its futures and its first-input check point back at the
        runner, so a finished runner sits in a reference cycle and whatever
        screens it held stayed until Python's full collection ran: stopping
        and starting again piled them up (phase 5 of the soak, 300 s: 1,710
        MB at most, 1,047 MB on average; with a collection after each stop
        1,067 / 558 MB). What is read after a run (learned looks, values,
        results, stats) is kept."""
        self.carried=self.first_input=None
        self.route_frame=None          # (last_frame stays: '읽은 화면' and the preview show it)
        # probe_cache is not swapped: a search still ending on a pool thread
        # would read the new one half-filled (review T73). It goes with the runner.
        self.recovery_thread=None
        self.recovery_rest=0.


def _adopt(*parts):
    """K01: the Runner's parts live in their own files but run in this
    module's namespace, so every name they use resolves here, as it did when
    they were written in this file."""
    import types
    for part in parts:
        for name, value in list(vars(part).items()):
            wrapper = None
            if isinstance(value, (staticmethod, classmethod)):
                wrapper, value = type(value), value.__func__
            if not isinstance(value, types.FunctionType):
                continue
            moved = types.FunctionType(value.__code__, globals(), value.__name__, value.__defaults__,
                                       value.__closure__)
            moved.__kwdefaults__ = value.__kwdefaults__
            moved.__doc__, moved.__qualname__ = value.__doc__, value.__qualname__
            moved.__dict__.update(value.__dict__)
            setattr(part, name, wrapper(moved) if wrapper else moved)


_adopt(SearchMixin, InputMixin, WaitMixin)
