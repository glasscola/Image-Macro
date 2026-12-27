"""Image Macro workflow editor."""
import os
# numpy's OpenBLAS starts a thread and a work buffer for every core when it is
# imported: about 740 MB of committed memory and 23 idle threads on a 32-core
# PC (12-22, T71). The program's own matrix work is tiny (3-colour vectors,
# 3x3 matrices), so one thread costs nothing. Set before numpy is imported.
for _blas in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(_blas, '1')
import ctypes
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except AttributeError:
    pass

import copy
import os
from pathlib import Path
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog
import uuid

from PIL import Image, ImageDraw, ImageGrab, ImageTk
from tkinterdnd2 import TkinterDnD

import core
from at_once import LetGo, drawn_first, held
from behind import Behind
import dialogs
from error_report import log_error, public_message, report
from editor_menu import open_editor_menu
from editor_shell import EditorShell
from editor_tools import EditorTools
import editor_model as em
import front_window
import loop_end
from image_files import IMAGE_TYPES,file_row,right_size
from input_gate import let_hand_first
import desktop
import message_box as messagebox
import mouse_overlay
import node_make
import tidy
import work_node
import path_group
import picture_first
import settings as stored_settings

# Leave CPU time for the input executor while a watch runs.
import cv2
cv2.setNumThreads(2)
from recording import DESKTOP_WINDOWS, Recorder
from screen_ui import select_screen, exclude, root_window_at, user
from macro_tabs import tab_count, tab_project, tab_steps
from parallel_run import ParallelRun
from words import after
from tab_editor import TabEditor
from app_extras import AppExtras
from batch_test_ui import BatchTestUI
from quick_input_ui import QuickInputUI
from saving import Saving
from schedules import Schedules
from library_page import PictureLibrary
import ui_theme as t

APP_TITLE='Image Macro v69'
CLOSE_WAIT=3.0
PATH_INK='#0F5CE8'          # a path drawn on a picture of the screen: the same in both looks
FONT='맑은 고딕'
NAMES={'point':'왼쪽 클릭','drag':'드래그','key':'키 입력','hold':'키 입력',
       'text':'글자 입력','scroll':'휠','image':'이미지','wait':'이미지 기다리기',
       'find':'이미지 찾기','condition':'이미지 확인','break':'반복 끝내기','continue':'다음 반복으로',
       'stop':'실행 끝내기','record':'녹화한 입력','delay':'기다리기','click':'찾은 위치 클릭','loop':'반복',
       'value_set':'횟수 세기','value_if':'횟수 조건','combo':'조건','area':'화면 변화 조건','snap':'화면 저장'}
# Names the program gives by itself; what the step does is shown for them.
OWN_NAMES=re.compile(r'(왼쪽|오른쪽|가운데|뒤로 버튼|앞으로 버튼) 클릭|더블 ?클릭|드래그|끌어 놓기|마우스 이동|'
                     r'(위|아래)로 (\d+칸 )?스크롤|가로 스크롤')



class App(EditorShell,EditorTools,PictureLibrary,QuickInputUI,AppExtras,Schedules,Saving,BatchTestUI,TabEditor,TkinterDnD.Tk):
    record_left_out,record_wait=0,0.       # recorded with the mouse for a node of keys: how many, and their time
    APP_VERSION='v69'

    def __init__(self,path=None):
        super().__init__()
        self.title(APP_TITLE)
        self.destroying=False
        icon = Path(__file__).with_name('image-macro.ico')
        self.option_add('*Font',(FONT,10))
        self.project=core.project()
        self.path=None
        self.dirty=False
        import autosave
        self.recovery=autosave.Recovery()        # P0-05: a copy 5 s after the last edit
        self.autosave_wait=autosave.Debounce(5.0)
        self.start_saving()                      # 12-24: into its own file once it has one
        self.undo_items=[]
        self.redo_items=[]
        self.selected=set()
        self.preview_cache={}
        self.queue=queue.Queue()
        self.runner=None
        self.mice=mouse_overlay.Mice(self)       # v69: the nodes' own mice on screen
        self.recorder=None
        self.run_status=''
        self.current=None
        self.run_words=self.run_told=''
        self.states={}
        self.iterations={}
        self.log=[]
        self.hotkeys=None
        self.load_settings()
        self.first_size()
        self.name_tabs()
        try:
            if icon.is_file():
                self.iconbitmap(default=str(icon))
        except (OSError,tk.TclError) as error:
            log_error('창 아이콘',error)
        self.build()
        import notice
        # P1-02: quiet notes that never take the focus and stay out of captures.
        self.notices=notice.Notices(self,enabled=self.settings['notices'],sound=self.settings['notice_sound'])
        self.try_hotkeys()
        self.tidy=tidy.Tidy()
        self.let_go=LetGo()
        self.press_behind=Behind(self)
        self.after(30,self.poll)
        self.protocol('WM_DELETE_WINDOW',self.close)
        self.bind_keys()
        if path:
            self.read(Path(path))
        self.render()
        if self.settings['tray_on_close'] or self.settings['hide_while_running']:
            self.start_tray()

    def first_size(self):
        """The smallest window, and a good first size for this screen."""
        k=t.window_scale(self)
        screen=self.winfo_screenwidth(),self.winfo_screenheight()
        self.minsize(min(round(680*k),screen[0]-40),min(round(480*k),screen[1]-100))
        if self.settings['geometry']==stored_settings.DEFAULTS['geometry']:
            w,h=min(round(1440*k),round(screen[0]*.9)),min(round(900*k),round(screen[1]*.84))
            self.geometry(f'{w}x{h}+{(screen[0]-w)//2}+{max(0,(screen[1]-h)//2-round(20*k))}')

    def button(self,parent,label,command,primary=False):
        return t.Btn(parent,label,command,kind='primary' if primary else 'plain',height=34,size=13)

    def editable(self):
        return not self.runner and not self.recorder and not self.busy

    def file_menu(self):
        if node_make.back(self) and self.free():
            import diagnostics
            # 12-24: only what a user does with a work. The checks of all pictures at
            # once are a developer's (--diag); similar pictures are told at capture.
            checks=[None,('개발: 기록…',self.show_log,True,False),('개발: 이미지 한꺼번에 시험…',self.batch_test_dialog,True,False),
                    ('개발: 비슷한 이미지 비교…',self.conflict_dialog,True,False)] if diagnostics.ENABLED else []
            open_editor_menu(self,self.file_button,[
                ('새로 만들기',self.new,True,False),
                ('열기…',self.open,True,False),
                *([] if self.saves_itself() else [('저장',self.save,True,False)]),
                ('다른 이름으로 저장…',lambda:self.save(True),True,False),
                *([('이전에 저장한 내용으로 되돌리기…',lambda:self.after_idle(self.earlier_menu),True,False)] if self.earlier_versions() else []),
                *([None,*recent] if (recent:=self.recent_entries()) else []),
                None,
                ('예약 실행…',self.schedule_dialog,True,bool(self.project.get('schedules'))),
                ('프로그램 설정…',self.settings_dialog,True,False),
                *([] if self.help_button.winfo_manager() else [('도움말',self.toggle_help,True,False)]),
                *checks,
            ])

    def abandon(self):
        if not self.inspector.commit() and not messagebox.askyesno('고치던 칸의 값이 맞지 않아요','그 칸은 바꾸지 않고 나갈까요?',parent=self,yes='나가기',no='계속 고치기'):
            return False
        # A capture or a condition stays until it is sure that the work goes: '저장할까요?' can be answered with 취소 (12-27)
        page=self.page if self.making is None and self.page_name() in ('capture','condition') else None
        if not (page.leave(True) if page else self.leave_page(away=True)) or not (node_make.back(self) or node_make.drop(self)):
            return False
        if not self.settled():
            return False
        if self.page is not None:
            self.close_page()
        return True

    def settled(self):
        """The work is saved, or the user lets it go."""
        if not self.dirty or self.save_before_leaving():
            return True
        if self.path is None and not self.project['images'] and not any(steps for steps,_ in self.works(self.project).values()):
            self.drop_recovery()        # made and taken back: there is nothing to save (12-27, it asked)
            return True
        choice=messagebox.askyesnocancel('저장하지 않은 내용이 있어요','지금까지 바꾼 내용을 저장할까요?',parent=self,yes='저장',no='저장하지 않기')
        if choice is False:
            self.drop_recovery()        # thrown away by the user: not offered again at the next start
            self.autosave_wait.touch()  # (the file dialog that follows may be cancelled: the work is still here)
        return self.save(away=True) if choice else choice is False

    def read(self,path):
        converted=[]
        recovered=None
        try:
            project=core.load(path,on_legacy_motion=converted.append)
        except Exception as e:
            project,answered=None,False
            log_error('작업 파일 열기',e)
            why='이 프로그램이 읽을 수 없는 파일이에요. 새 버전에서 만든 작업이면 프로그램을 새 버전으로 바꿔 주세요.' if isinstance(
                e,(KeyError,AttributeError,TypeError,IndexError)) else public_message(e)
            for backup in core.backups(path):
                try:
                    candidate=core.load(backup,on_legacy_motion=converted.append)
                except Exception:
                    continue
                when=time.strftime('%Y-%m-%d %H:%M',time.localtime(backup.stat().st_mtime))
                if messagebox.askyesno('작업을 열 수 없음',f'{why}\n\n이전에 저장한 내용({when})이 남아 있어요. 그 내용으로 열까요?',parent=self,yes='이전 내용으로 열기'):
                    project,recovered=candidate,backup
                answered=True
                break
            if project is None:
                if not answered:
                    messagebox.showerror('작업을 열 수 없음',why,parent=self)
                return
        had_flow=self.take_project(project,path)
        self.remember_project(path)
        self.forget_schedules()
        self.project_opened=True
        if recovered:
            self.dirty=True
            self.file_stamp=None           # the file on the disk is damaged: only 저장 writes over it
            self.update_header()
            self.status.configure(text='이전에 저장한 내용으로 열었어요. 저장하면 현재 파일을 바꿔요.')
        elif converted:
            self.status.configure(text=f'예전 버전의 움직이는 이미지 {converted[0]}개를 멈춘 이미지로 바꿔 열었어요.')
        elif had_flow:
            self.status.configure(text='예전 버전에서 만든 이동·반복 설정은 실행하지 않아요. 파일에는 그대로 남아 있어요.')

    def take_project(self,project,path):
        """Show a project that was just loaded; True when it had an old flow."""
        core.expand_image_clicks(project)
        project.pop('keep_learned',None)       # 12-24: looks found in a run are not kept in the file any more
        # The flow of very old versions does not run any more; it stays in the file.
        old_flow={k:project.pop(k) for k in ('ranges','routes','repeat_enabled') if k in project}
        had_flow=bool(old_flow.get('ranges') or old_flow.get('routes'))
        if had_flow:
            project['saved_flow']=old_flow
        self.project,self.path=project,path
        self.reset()
        return had_flow

    def reset(self):
        self.active_tab=0
        self.name_tabs()            # a new one too: a node knows its macro by this
        self.at_start=self.path is None
        self.take_view()
        self.clear_tab_run()
        self.status.configure(text='준비')
        self.selected.clear()
        self.group_shown=None
        self.preview_cache.clear()
        self.states.clear()
        self.run_log.clear()
        self.record_dirty=True
        self.undo_items.clear()
        self.redo_items.clear()
        self.dirty=False
        self.file_settled()
        self.hide_result()
        self.render()
        if self.page is None and not self.start_box.winfo_manager():
            self.view.restore_scroll()

    def new(self):
        if self.editable() and self.abandon():
            self.project,self.path=core.project(),None
            self.forget_schedules()
            self.reset()

    def open(self):
        if self.editable() and self.abandon():
            filename=filedialog.askopenfilename(parent=self,filetypes=[('Image Macro','*.imacro.json'),('JSON','*.json')])
            if filename and self.editable():        # a schedule or a hotkey may have started a run meanwhile
                self.read(Path(filename))

    def save(self,as_new=False,away=False):
        """away: what is open was asked about already (abandon)."""
        if not node_make.back(self):        # what is open in a node goes into it first
            return False
        if not self.free() or not self.typed():
            return False
        if not away and self.page_name() in ('capture','condition') and not self.leave_page():      # what is set there belongs to it too (12-27)
            return False
        path=self.path
        if not path or as_new:
            name=filedialog.asksaveasfilename(parent=self,defaultextension='.imacro.json',
                                             filetypes=[('Image Macro','*.imacro.json')])
            if not name:
                return False
            path=Path(name)
            if path.suffix.lower()!='.json':       # '메모.txt': the list of works would not show it
                path=path.with_name(path.name+'.imacro.json')
                if path.exists() and not messagebox.askyesno('같은 이름의 파일이 있어요',f'‘{path.name}’ 파일이 이미 있어요. 바꿀까요?',parent=self,yes='바꾸기'):
                    return False
        kept,first=None,path!=self.path
        try:
            data=dict(self.project,editor_view=self.kept_view())
            if core.needs_v2(data) and path.is_file() and core.file_version(path)==1:
                # An older version of the app reads a version 1 file: it stays.
                kept,path=path,core.new_version_path(path)
            with self.save_lock:
                self.save_ticket+=1           # a write of its own still waiting is older than this
                core.save(data,path)
        except FileNotFoundError as e:
            log_error('저장',e)
            if messagebox.askyesno('저장할 폴더를 찾을 수 없어요','폴더를 옮겼거나 이름을 바꿨을 수 있어요. 다른 곳에 저장할까요?',parent=self,yes='다른 곳에 저장'):
                return self.save(True,away)
            return False
        except Exception as e:
            messagebox.showerror('저장 실패',report('저장',e),parent=self)
            return False
        self.project['version']=data['version']
        self.drop_recovery(self.path)
        self.path,self.dirty=path,False
        self.file_settled()
        self.drop_recovery(path)
        self.update_header()
        self.remember_project(path)
        self.say(f'새 조건을 쓰는 작업이라 ‘{path.name}’으로 저장했어요. 이전 파일은 그대로 있어요.' if kept else
                 '저장했어요. 이제부터 고치면 저절로 저장돼요.' if first and self.saves_itself() else '저장했어요.')
        return True

    def close(self):
        panel=getattr(self,'repeat_panel',None)
        if panel is not None:
            panel.dismiss()          # what it shows is kept before anything asks about saving
        if self.settings['tray_on_close'] and not self.quitting and not self.runner and not self.recorder:
            if self.hide_to_tray():
                self.closing_since=None
                return
        if self.busy:
            self.close_tries=getattr(self,'close_tries',0)+1
            if self.busy_stop:
                self.busy_stop()
            if self.close_tries<30:
                self.after(100,self.close)
                return
        self.close_tries=0
        if self.runner:
            closing,started=getattr(self,'closing_since',None) or (None,0)
            if closing is not self.runner:      # (the time of an earlier run says nothing of this one)
                started=time.monotonic()
                self.closing_since=self.runner,started
                self.stop('창 닫기')
            if time.monotonic()-started<CLOSE_WAIT:
                self.after(100,self.close)
                return
            # The run did not end (a program it waits on may be frozen):
            # let go of every key and button, then close anyway.
            self.runner.cancel.set()
            self.release_run_inputs()
            log_error('창 닫기',RuntimeError(f'실행이 {CLOSE_WAIT:g}초 안에 끝나지 않아 강제로 닫음'))
            self.runner=None
            self.forced_close=True
        if self.recorder:
            self.toggle_record()
            self.after(80,self.close)
            return
        if self.abandon():
            self.drop_recovery()
            self.save_settings()
            self.stop_tray()
            self.notices.destroy()
            self.destroy()
            if getattr(self,'forced_close',False):
                os._exit(0)  # worker threads of the stuck run would keep the process alive
        else:
            self.closing_since=None
            self.quitting=False         # (only here: while a run ends, '끝내기' must stay what was asked)

    def release_run_inputs(self):
        runner=self.runner
        runners=list(runner.runners.values()) if isinstance(runner,ParallelRun) else [runner]
        for item in runners:
            inp=getattr(item,'input',None)
            if inp is not None:
                try:
                    inp.release()
                except Exception as error:
                    log_error('강제 종료 입력 정리',error)

    def report_callback_exception(self,kind,error,trace):
        """A failing button or timer: record it locally, tell the user briefly."""
        error.__traceback__=trace
        said=report('화면 동작',error)
        try:
            self.status.configure(text=said)
        except tk.TclError:
            pass

    def destroy(self):
        if self.destroying:
            return
        self.destroying=True
        if getattr(self,'waits_for',None) is not None:
            self.waits_for.set(True)        # a wait for work behind would never end: the program stayed, unseen (T133)
        # Disarm this interpreter's timers before widgets delete their Tcl commands.
        # Each widget still owns the cleanup of its registered commands.
        for job in self.tk.splitlist(self.tk.call('after','info')):
            self.tk.call('after','cancel',job)
        if self.hotkeys is not None:
            self.hotkeys.stop()
        super().destroy()
        if getattr(self,'tidy',None) is not None:
            self.tidy.end()

    def update_capture_exclusion(self,enabled):
        try:
            exclude(self,enabled)
        except (OSError,tk.TclError) as error:
            self.event('log',f'편집기 캡처 제외 · {report("캡처 제외",error)}')

    def locate(self,uid,items=None):
        if items is None:
            items=self.tab_steps
        for i,s in enumerate(items):
            if s['id']==uid:
                return items,i,s
            for branch in ('children','otherwise'):
                result=self.locate(uid,s[branch])
                if result:
                    return result
        return None

    def caption(self,s):
        kind=s['kind']
        asset=self.project['images'].get(s['image'],{})
        title=NAMES[kind] if s['name']==core.KINDS[kind] else path_group.shown_name(s['name'])
        desc=''
        if kind=='image':
            title=asset.get('name') or '이미지'
            wait='계속 기다림' if s.get('wait_forever') else f'최대 {s["timeout"]:g}초'
            if s['image_mode']=='once':
                wait='한 번 확인'
            if core.repeat_waits_for_image(s,self.project.get('workflow_repeats',1)==0):
                wait='반복 중 · 나타날 때까지 기다림'
            desc=wait
            if s.get('alternates'):
                desc+=f' · 다른 모양 {len(s["alternates"])}개'
            anchor=self.project['images'].get((s.get('anchor') or {}).get('image'))
            if anchor:
                desc+=f' · 기준점 ‘{anchor.get("name","기준")}’ 옆'
            if s.get('context'):
                desc+=' · 주변 정보로 구별'
            import search_scope
            if search_scope.mode(s)!='all':
                desc+=f' · 범위 {search_scope.label(s)}'
        elif kind in ('point','drag','scroll') and s['name']==core.KINDS[kind]:
            title=em.mouse_words(s)
        elif kind=='loop' and 'keys_to' in s:
            title,desc='키보드 노드',em.key_node_words(s)
        elif kind=='loop':
            title=em.loop_words(s)
            desc=loop_end.words(s,self.image_name)
            off=sum(1 for c in s['children'] if not c['enabled'])
            if off:
                desc+=(' · ' if desc else '')+f'꺼진 단계 {off}개 건너뜀'
        elif kind=='area':
            # Stabilisation P0-05: what the run judges (em.area_words), not a
            # count of areas ('영역 5곳 중 모두 바뀌면' for 1·3·5 / 2·4 before).
            title='화면 변화 조건'
            desc=em.area_words(s)+(' · 맞을 때까지 기다림' if s.get('wait_forever') else f' · 최대 {s["timeout"]:g}초')
        elif kind=='snap':
            cfg=s.get('snap') or {}
            title=f'화면 저장 · {cfg.get("name") or "화면"}'
            marks=len(cfg.get('markers') or ())
            desc=f'{cfg.get("fmt","png").upper()} · 멈춘 뒤 {cfg.get("stable",.5):g}초'+(f' · 함께 보여야 할 이미지 {marks}개' if marks else '')
        elif kind=='record':
            if s['name']==core.KINDS[kind]:
                title=em.mouse_words(s) or NAMES[kind]
            elif OWN_NAMES.fullmatch(s['name']):
                title=em.mouse_words(s) or s['name']
            desc=s.get('window_title','') or (f'{path_group.duration(s["events"]):.1f}초 · 지점 {len(s["events"])}개'
                                             if path_group.is_path(s) else f'입력 {len(s["events"])}개')
        elif kind in ('key','hold'):
            title=em.key_words(s)
        elif kind=='text':
            desc=s['text'].replace('\n',' ')[:70]
        elif kind=='click' and s.get('configured_target'):
            words=em.mouse_words(s)
            title='찾은 위치 '+('클릭' if words=='왼쪽 클릭' else words)
            origin=self.locate(s['source'])
            image=self.project['images'].get(origin[2]['image'],{}) if origin else {}
            desc=image.get('name','원본 단계 확인')+' · '+words
        elif kind=='delay':
            title=f'{s["seconds"]:g}초 기다리기'
        elif kind=='value_set':
            title=f'{s["var"]} '+(f'값을 {s["amount"]}{after(s["amount"],"으로","로")}' if s['op']=='set' else
                                  f'{abs(s["amount"])} {"빼기" if s["amount"]<0 else "더하기"}')
        elif kind=='value_if':
            n=s['amount']
            title=f'{s["var"]} 값이 {n}'+{'==':after(n,'이면','면'),'!=':after(n,'이','가')+' 아니면','>':'보다 크면','<':'보다 작으면'}.get(
                s['test'],f' {core.VALUE_TESTS[s["test"]]}이면')
            desc=f'맞을 때 {len(s["children"])}개 · 아닐 때 {len(s["otherwise"])}개'
        elif kind=='combo':
            import combo
            desc=combo.sentence(s,self.image_name)
            desc+=f'  ·  맞을 때 {len(s["children"])}개'+(f' · 아닐 때 {len(s["otherwise"])}개' if s['otherwise'] else '')
            if s.get('wait_forever') or (s['failure']=='stop' and not s['otherwise']
                                         and self.project.get('workflow_repeats',1)==0):
                desc+=' · 맞을 때까지 기다림'
            else:
                desc+=f' · 최대 {s["timeout"]:g}초'
        elif kind in ('condition','wait','find'):
            desc=asset.get('name','이미지 없음')
        if s.get('before'):
            desc+=f'  ·  시작 전 {round(s["before"],2):g}초'
        return title,desc

    def edit_mask(self,s,choice=None):
        """The same page for a picture that is already registered, with one
        of its ways to look (capture_page.CHOICES) chosen."""
        from capture_page import CapturePage
        found=self.step_of(s['id'])
        asset=found and self.project['images'].get(found[1].get('image'))
        if not asset or not self.editable() or not self.leave_page() or not self.select([s['id']]):
            return
        page=CapturePage(self.page_box,self,core.decode_image(asset['data']),step=found[1],asset=asset)
        self.open_page(page)
        if choice:
            page.modes.pick(choice)

    recognition_mode_dialog=edit_mask

    def asset(self,image,name,roi=None,*,keep=True,**cut):
        """A picture into the work (inside an edit); its id. keep: into the
        picture library too, as it is once the edit is done."""
        uid=uuid.uuid4().hex
        self.project['images'][uid]=self.new_asset(image,name,roi,**cut)
        if keep:
            self.after_idle(self.keep_picture,uid)
        return uid

    def new_asset(self,image,name,roi=None,*,mask=None,strict=False,mask_source=None,alpha=None):
        right_size(image)
        info=dict(name=name,data=core.encode_image(image))
        if mask is not None:
            info.update(mask=core.encode_mask(mask),mask_source=mask_source or 'manual')
        if alpha is not None:
            info['alpha']=core.encode_mask(alpha)
        if strict:
            info['strict']=True
        if roi:
            x,y,w,h=roi
            for m in desktop.monitors():
                a,b,c,d=m['rect']
                if a<=x+w/2<a+c and b<=y+h/2<b+d:
                    info.update(dpi=m['dpi'],capture_rect=list(roi))
                    break
            taken=getattr(self,'last_selection',None)
            if taken and tuple(taken['rect'])==tuple(roi) and taken.get('window_rect'):
                info['capture_window']=list(taken['window_rect'])
        core.describe_asset(info)
        return info

    def add_image(self,image,name='화면 대상',roi=None,at=None,replace=None,window=None,window_scope=False,control=None,
                  *,mask=None,strict=False,mask_source=None,alpha=None):
        """A picture as a new step (or in the place of another one's)."""
        row=dict(image=image,name=name,mask=mask,strict=strict,mask_source=mask_source,alpha=alpha)
        scope=dict(window=window,window_scope=bool(window and window_scope),uia=control if window else None,context=None)
        made=self.add_images([row],at,replace,roi,scope)
        return made[0] if made else None

    def add_images(self,rows,at=None,replace=None,roi=None,scope=None):
        """Every picture as a step after the last one; undone at once. Another picture for a step
        that is there keeps the place it is looked for (12-27: it became the whole screen)."""
        if not self.editable():
            return None
        items,pos=self.insertion() if at is None else at
        where=self.address(items)
        if where is None:
            items,pos=self.insertion()
            where=self.address(items)
        scope=scope or dict(window=None,window_scope=False,uia=None,context=None)
        node,told=getattr(at,'node',''),[]        # a node of keys that is to begin with this picture
        if node and len(rows)>1:
            self.refuse('노드는 이미지 하나로 시작해요. 이미지를 하나만 골라 주세요.')
            return None

        def fn():
            made=[]
            for n,row in enumerate(rows):
                if 'asset' in row:            # from the picture library, with its cut-out
                    uid=self.own_picture(row['asset'])
                else:
                    cut={k:row.get(k) for k in ('mask','mask_source','alpha')}
                    uid=self.asset(row['image'],row['name'],roi,strict=row.get('strict',False),**cut)
                if replace:
                    s=self.step_of(replace['id'])[1]
                    s.update(image=uid,**(copy.deepcopy(scope) if roi or scope.get('window') else dict(uia=None,context=None)))
                else:
                    s=core.step('image')
                    s.update(image=uid,image_action='actions',wait_forever=True,**copy.deepcopy(scope))
                    self.default_scope(s)
                    self.at_address(where).insert(pos+n,s)
                    self.join_group(s)
                    if node:
                        told.append(picture_first.join(self,node,s))
                made.append(s['id'])
            em.settle(self.project,where[0])
            return made
        made=self.edit(fn,lambda ids:ids[-1:])
        if not made:
            return None
        self.reveal(made[-1])
        if told:
            self.say(told[-1])
        return [self.step_of(u)[1] for u in made]

    def default_scope(self,s,options=None):
        """A new step searches the tab's chosen scope; without one, the
        whole screen (12-24), and for a node the window it was captured in."""
        import search_scope as scope
        if scope.mode(s)=='window':
            return
        options=self.tab_options if options is None else options      # of the work it goes to
        chosen=options.get('search_scope')
        try:
            if isinstance(chosen,dict):
                kind=chosen.get('kind')
                if kind=='monitor' and chosen.get('monitor'):
                    scope.apply(s,'monitor',monitor=chosen['monitor'])
                elif kind=='window' and s.get('window'):
                    scope.apply(s,'window')
                elif kind=='rect' and chosen.get('roi'):
                    from window_scope import window_rect
                    scope.apply(s,'rect',roi=chosen['roi'],window_rect=window_rect(s['window']) if s.get('window') else None)
                return
            if (options.get('board') or self.making is not None) and s.get('window') and s['kind']!='combo':
                scope.apply(s,'window')       # a node looks after its own window (12-24)
        except Exception:
            pass

    def scope_rect(self,s):
        """The step's search rectangle on the current screen (None: all)."""
        import search_scope as scope
        from window_scope import find_window, window_rect
        if scope.mode(s)=='window':
            return find_window(s['window'],desktop.bounds())
        rect=scope.resolve(s,desktop.bounds(),desktop.monitors(),window_rect)[0]
        return None if rect is scope.MISSING else rect

    def attach_context(self,s,selection):
        """Store the surroundings found for a new capture (see auto_landmark)."""
        found=selection.get('context') if selection else None
        if not found or not s:
            return
        image,rect,point=found
        x,y,w,h=rect
        uid=self.asset(image,'주변 정보',rect,keep=False)
        s['context']=dict(image=uid,dx=point[0]-(x+w/2),dy=point[1]-(y+h/2))

    def capture_target(self,at=None,replace=None):
        if self.editable() and self.inspector.commit() and self.leave_page():
            select_screen(self,'image',lambda im,roi:self.edit_capture(im,roi,at,replace))

    def edit_capture(self,image,roi=None,at=None,replace=None):
        """The page where a new picture is settled before it is added."""
        from capture_page import CapturePage
        if not self.editable():
            return
        if min(image.size)<4 or max(image.size)>8000:
            self.refuse('이미지는 가로·세로 4~8,000픽셀이어야 해요.')
            return
        selection=getattr(self,'last_selection',None)
        if selection is None or roi is None or tuple(selection['rect'])!=tuple(roi):
            selection=None
        found=self.step_of(replace['id']) if replace else None
        self.open_page(CapturePage(self.page_box,self,image,step=found and found[1],at=at,roi=roi,selection=selection))

    def file_asset(self,path):
        return self.new_asset(**file_row(path))

    def image_files(self,paths,at=None,replace=None):
        rows,wrong=[],[]
        for path in paths:
            try:
                rows.append(file_row(path))
            except Exception as e:
                wrong.append(f'‘{Path(path).name}’\n{report("이미지 열기",e)}')
            if replace and rows:
                break
        if wrong:                             # one message with the names, and the others still come in (12-27)
            messagebox.showerror('이미지 열기','\n\n'.join(wrong[:5])+(f'\n\n그 밖에 {len(wrong)-5}개도 열지 못했어요.' if len(wrong)>5 else ''),parent=self)
        if rows:
            self.add_images(rows,at,replace)

    def import_images(self,at=None,replace=None):
        if self.editable():
            paths=filedialog.askopenfilenames(parent=self,filetypes=[
                ('이미지',' '.join('*.'+x for x in IMAGE_TYPES)),('모든 파일','*.*')])
            self.image_files(paths,at,replace)

    def drop(self,event):
        paths=self.tk.splitlist(event.data)
        if not self.editable():
            return
        if len(paths)==1 and paths[0].lower().endswith('.imacro.json'):
            if self.abandon():
                self.read(Path(paths[0]))
        elif self.page is not None:
            self.refuse('이 화면을 닫은 뒤 이미지를 넣으세요.')
        else:
            at=None if self.start_box.winfo_manager() else self.view.file_target(event.x_root,event.y_root)
            self.image_files(paths,at)

    def paste(self):
        if not self.editable() or self.page is not None or self.paste_steps():
            return
        try:
            image=ImageGrab.grabclipboard()
        except OSError as e:
            self.refuse(report('클립보드 이미지',e))
            return
        if isinstance(image,Image.Image):
            self.add_image(image,'붙여넣은 이미지')
        elif isinstance(image,list):
            self.image_files(image)
        else:
            self.refuse('클립보드에 이미지가 없어요. ‘이미지 캡처’로 화면에서 바로 담을 수도 있어요.')

    def pick_motion(self,kind,at=None,replace=None,delta=0):
        """delta: the notches of a wheel step (up is positive); without one it is asked first."""
        if not self.editable():
            return
        if kind=='scroll' and not delta:
            self.wheel_dialog(at,replace)
            return
        from screen_ui import attach,pointer_window

        def picked(frame,origin,points,path=None):
            a,b=points
            x,y=a
            window=pointer_window(x,y)
            if window:
                from screen_ui import executable
                window['exe']=executable(window['pid'])
            preview=frame.crop((x-origin[0]-50,y-origin[1]-30,x-origin[0]+50,y-origin[1]+30))
            anchor=attach(a,window)
            first=dict(type='mouse',button='left',down=True,x=x,y=y,anchor=anchor,delay=0)
            last=dict(type='mouse',button='left',down=False,
                      x=b[0] if kind=='drag' else x,y=b[1] if kind=='drag' else y,
                      anchor=attach(b if kind=='drag' else a,window),delay=.08)
            events=[first,last]
            name={'drag':'드래그','scroll':f'{"아래" if delta<0 else "위"}로 {abs(delta)}칸 스크롤'}.get(kind,'왼쪽 클릭')
            if kind=='point_move':
                events,name=[dict(type='move',x=x,y=y,anchor=anchor,delay=0)],'마우스 이동'
            if kind=='scroll':
                events=[dict(type='scroll',x=x,y=y,dx=0,dy=delta,anchor=anchor,delay=0)]
            if kind in ('drag','point_move'):
                path=path or ([(b,.3)] if kind=='drag' else [])
                if kind=='point_move' and all(abs(q[0]-x)<4 and abs(q[1]-y)<4 for q,_ in path):
                    path=[]                       # one click: just go there
                previous=0
                moves=[]
                for point,elapsed in path:
                    moves.append(dict(type='move',x=point[0],y=point[1],
                                      anchor=attach(point,window),delay=min(5,elapsed-previous)))
                    previous=elapsed
                events[1:1]=moves
                if kind=='point_move' and moves:
                    name=path_group.NAME
            values=dict(kind='record',name=name,
                        preview=core.encode_image(preview),events=events,
                        window_title=(window or {}).get('title',''))
            if replace:
                self.change(replace,**values)
            else:
                s=core.step('record')
                s.update(values)
                self.insert(s,at)
        select_screen(self,{'point_move':'path','scroll':'spot'}.get(kind,kind),picked)

    def text_dialog(self,at=None,replace=None):
        value=dialogs.ask(self,'글자 입력','실행할 때 쓸 글자를 적으세요.',replace['text'] if replace else '')
        if value is None:
            return
        if not value:
            self.refuse('글자를 적지 않아 바꾸지 않았어요.' if replace else '글자를 적지 않아 단계를 넣지 않았어요.')
            return
        if replace:
            self.change(replace,text=value)
        else:
            s=core.step('text')
            s['text']=value
            self.insert(s,at)

    def dialog(self,title):
        win=drawn_first(tk.Toplevel(self))
        win.title(title)
        win.configure(bg=t.WHITE)
        win.transient(self)
        win.minsize(t.px(390),t.px(80))
        # Open over the main window, not at the system's default spot, which
        # may be under another program's window or on another screen.
        try:
            win.geometry(f'+{self.winfo_rootx()+60}+{self.winfo_rooty()+80}')
        except tk.TclError:
            pass
        win.grab_set()
        win.focus_set()                 # Esc closes it at once; a field of the window takes it over
        return win

    def preview_positions(self, step, editor=None):
        from screen_ui import resolve
        windows=[w for w in (self,editor) if w is not None]
        for w in windows:
            w.withdraw()

        def show():
            try:
                points=[resolve(e['anchor'],False) if e.get('anchor') else (e['x'],e['y'])
                        for e in step['events'] if 'x' in e and 'y' in e]
                left=min(x for x,_ in points)-120
                top=min(y for _,y in points)-95
                width=max(x for x,_ in points)-left+120
                height=max(y for _,y in points)-top+95
                screen=desktop.capture((left,top,width,height))
                screen.thumbnail((740,440))
                sx,sy=screen.width/width,screen.height/height
                path=[((x-left)*sx,(y-top)*sy) for x,y in points]
                draw=ImageDraw.Draw(screen)
                if len(set(path))>1:
                    draw.line(path,fill='white',width=7)
                    draw.line(path,fill=PATH_INK,width=4)
                for x,y in {path[0],path[-1]}:
                    draw.ellipse((x-6,y-6,x+6,y+6),fill=PATH_INK,outline='white',width=2)
            except (RuntimeError,OSError) as error:
                for w in windows:
                    w.deiconify()
                messagebox.showerror('위치 보기',report('위치 보기',error),parent=windows[-1])
                return
            for w in windows:
                w.deiconify()
            win,body,foot=dialogs.form(self,'클릭 위치와 마우스 경로')
            photo=ImageTk.PhotoImage(screen)
            label=tk.Label(body,image=photo,bg=t.WHITE)
            label.image=photo
            label.pack()
            dialogs.buttons(win,foot,'닫기',win.destroy,close=None)
        self.after(120,show)

    def toggle_record(self,at=None):
        if self.runner:
            return
        if self.recorder:
            if not getattr(self,'record_stopping',False):
                self.record_stopping=True
                self.recorder.stop()
                self.queue.put(('record_finished',None))
            return
        if self.busy or self.grab_current() or not self.inspector.commit() or not self.leave_page():
            return
        self.at_start=False
        self.record_at=self.insertion() if at is None else at
        if self.tab_options.get('board') and self.record_at[0] is self.tab_steps:
            self.record_instead=None
            self.refuse('녹화를 넣을 노드를 먼저 고르세요. 노드 안에 기록해요.')
            return
        self.record_ids,self.record_by_button=[],False
        owner=next((s for s in core.walk(self.tab_steps) if s['children'] is self.record_at[0]),None)
        dest=self.caption(owner)[0] if owner else '다음 단계'
        self.record_added,self.record_left_out,self.record_wait=0,0,0.
        try:
            self.recorder=Recorder(lambda *row:self.queue.put(('record_row',row)))
        except OSError as error:
            # Own Win32 hooks (win_input.py) report a failed start; the
            # half-started one is already stopped (review T53, 12-22).
            self.recorder=None
            log_error('녹화 시작',error)
            self.refuse('녹화를 시작하지 못했어요. 잠시 뒤 다시 눌러 주세요.')
            return
        self.status.configure(text=f'{dest} · 녹화 중 · {self.hotkey_name("record_end")} 키로 끝내기')
        self.render()
        from record_view import RecordView
        making=self.making
        self.record_overlay=RecordView(self,making.number if making else f'‘{dest}’ 안' if owner else '작업 순서',self.end_record,
            self.hotkey_name('record_end'),only_keys=bool(making and making.keys_only),near=making and making.window_place())
        self.iconify()

    def end_record(self):
        """By the button of its small window: the way there is not part of it (12-27)."""
        self.record_by_button=True
        self.toggle_record()

    def record_row(self,label,events,image,window_title):
        if not self.recorder:
            return
        s=core.step('record')
        if self.making is not None and self.making.left_out(dict(s,events=events)):
            self.record_left_out+=1             # the mouse in a node of keys: its time is still waited
            self.record_wait+=sum(e['delay'] for e in events)
            return
        before=events[0]['delay']+self.record_wait if self.record_added else 0
        self.record_wait=0.
        events[0]['delay']=0
        s.update(name=label,events=events,before=before,window_title=window_title)
        if image is not None:
            from PIL import ImageDraw
            p=image.copy()
            center=(p.width//2,p.height//2)
            ImageDraw.Draw(p).ellipse((center[0]-5,center[1]-5,center[0]+5,center[1]+5),
                                     fill=PATH_INK,outline='white',width=2)
            s['preview']=core.encode_image(p)
        items,at=self.record_at
        if self.record_added and before<.23 and all(e['type']=='scroll' for e in events):
            previous=items[at-1]
            old=previous['events']
            if old and previous['name']==label and previous.get('window_title')==window_title and all(e['type']=='scroll' for e in old):
                events[0]['delay']=before
                old.extend(events)
                self.recorded()
                self.record_overlay.added(label,events,self.record_added)
                self.render()
                return
        self.insert(s,(items,at),snapshot=self.record_added==0)
        self.record_ids.append(s['id'])
        self.record_at=(items,at+1)
        self.record_added+=1
        self.recorded()
        self.record_overlay.added(label,events,self.record_added)

    def recorded(self):
        """Each recorded step is a change of its own: the work may have saved itself since the first one, and the later
        ones were lost at closing (T132, 12-26)."""
        self.dirty=True
        self.autosave_wait.touch()

    def settle_recording(self):
        """After a recording: its steps become one group, or stand in the
        place of the step that was recorded again."""
        old,self.record_instead=getattr(self,'record_instead',None),None
        ids=[u for u in getattr(self,'record_ids',[]) if self.step_of(u)]
        if not ids:
            return
        before=tab_steps(self.undo_items[-1],self.active_tab) if self.undo_items else []      # as it was at the first recorded step
        if self.record_by_button and len(ids)>1 and all(e['type']=='move' for e in self.step_of(ids[-1])[1]['events']):
            em.remove(self.project,self.active_tab,{ids.pop()})        # only the way to '녹화 끝내기'
            self.record_added-=1
            self.status.configure(text=f'녹화를 끝냈어요 · 단계 {self.record_added}개 추가')
        if old and self.step_of(old):
            em.remove(self.project,self.active_tab,{old})
            em.settle(self.project,self.active_tab)
        top=[s for s in self.tab_steps if s['id'] in ids]
        if self.making is None and len(top)>1 and len(top)==len(ids) and not any(s.get('group') for s in top):
            em.make_group(self.project,self.active_tab,ids,'녹화된 입력')
        joined=work_node.follow(self,self.active_tab,before)
        if joined:
            self.after(0,work_node.show,self,joined)
        self.recorded()
        self.selected={ids[-1]}

    def runnable_tabs(self):
        return [index for index in range(tab_count(self.project))
                if any(step['enabled'] for step in tab_steps(self.project,index))]

    # -- P0-01 run scope, P1-05 presets ------------------------------------
    def run_scope_entries(self):
        from desktop import monitors
        from search_scope import monitor_name
        p=self.project
        now=p.get('run_scope')
        def put(value):
            self.edit(lambda:p.__setitem__('run_scope',value))
        out=[('제한 없음',lambda:put(None),True,now is None)]
        for m in monitors():
            v={'kind':'monitor','monitor':m['device']}
            out.append((monitor_name(m['device'])+' 안에서만',lambda v=v:put(v),True,now==v))
        out.append(('창 고르기…',lambda:self.pick_scope_window(put),True,bool(now) and now.get('kind')=='window'))
        out.append(('영역 그리기…',lambda:select_screen(self,'image',lambda _,roi:put({'kind':'rect','roi':[int(v) for v in roi]})),
                    True,bool(now) and now.get('kind')=='rect'))
        return out

    def pick_scope_window(self,put):
        """One click on the window a run may use, and nothing outside it."""
        import window_scope
        def picked(_frame,_origin,points,*_rest):
            handle=window_scope.handle_at(*points[0])
            window=window_scope.describe(handle) if handle else None
            if window is None or window['cls'] in DESKTOP_WINDOWS:
                self.refuse('그 자리에는 고를 수 있는 창이 없어요. 창 위를 눌러 주세요.')
            else:
                put({'kind':'window','window':window})
        select_screen(self,'window',picked)

    def preset_entries(self):
        presets=self.project.get('presets') or []
        out=[(f'‘{q["name"]}’로 실행',lambda q=q:self.run(preset=q),bool(self.editable()),False) for q in presets]
        out.append(('지금 설정 저장해 두기',self.save_preset,len(presets)<20,False))
        out+=[(f'‘{q["name"]}’ 지우기',lambda n=n:self.edit(lambda:self.project['presets'].pop(n)),True,False)
              for n,q in enumerate(presets)]
        return out

    def save_preset(self):
        import dialogs
        name=dialogs.ask(self,'설정 저장해 두기','이름 (속도, 반복 횟수, 꺼진 단계, 움직일 곳을 기억해요)','')
        if not name or not name.strip():
            return
        preset=em.make_preset(self.project,name,self.active_tab)
        preset['tab']=self.active_tab
        self.edit(lambda:self.project.setdefault('presets',[]).append(preset))
        self.say(f'지금 설정을 ‘{preset["name"]}’ 이름으로 저장해 두었어요.')

    def run_shown(self):
        """실행 and its key (12-24): the work that is seen, not the others of the
        file too, now that the kinds of work are one click apart."""
        if not any(s['enabled'] for s in self.tab_steps):
            self.refuse('이 작업에는 실행할 단계가 없어요.')
            return
        self.run(current_only=True)

    def alike_tabs(self):
        """The works with something to run of the kind that is shown: from a keyboard macro no image macro begins (12-27)."""
        return [index for index in self.runnable_tabs() if self.work_kind(index)==self.work_kind()]

    def run_alike(self):
        self.run(only=self.alike_tabs())

    def run(self,current_only=False,preset=None,only=None):
        indices=self.runnable_tabs() if only is None else only
        if preset is not None:
            current_only=True
            self.active_tab=min(preset.get('tab',0),tab_count(self.project)-1)
        if current_only:
            indices=[index for index in indices if index==self.active_tab]
        if not self.editable() or not indices or not self.inspector.commit() or not self.leave_page():
            return
        project,indices=work_node.once(self.project,indices) if only is None and not current_only else (self.project,indices)
        if preset is not None:
            try:
                project=em.apply_preset(self.project,preset,self.active_tab)
            except ValueError as e:
                self.refuse(str(e))
                return
        if not self.ready_to_run(indices,project):
            return
        self.close_help()
        try:
            editor_handle=user.GetAncestor(self.winfo_id(),2)
            emit=lambda k,v:self.queue.put((k,v))
            options=dict(editor_at=lambda x,y:bool(editor_handle) and root_window_at(x,y)==editor_handle,
                         manual=self.settings['mouse_mode']=='manual')      # v69: a mouse per node
            import diagnostics
            if diagnostics.DRY_RUN:
                # Developer dry run (--dry-run): nothing is sent, every input is logged.
                def dry(kind,*args):
                    if kind=='raw':
                        return
                    diagnostics.clicked(kind)
                    emit('log',f'미리보기 · {kind} · {args[:2] if kind!="event" else args[0].get("type")}')
                    if kind in ('configured_click','click','move','down','up') and len(args)>=2:
                        emit('dry_mark',(int(args[0]),int(args[1])))
                options['output']=dry
            source=copy.deepcopy(project)
            if len(indices)==1:
                index=indices[0]
                notify=lambda kind,value:emit(kind,value) if kind=='done' else emit('single_tab_event',(index,kind,value))
                from watch_board import make_runner
                self.runner=make_runner(tab_project(source,index),notify,**options)
                self.runner.tab_index=index
            else:
                self.runner=ParallelRun(source,indices,emit,**options)
            let_hand_first(self.runner,self.toolbar_controls.winfo_id())
            import run_summary
            steps=[q for i in indices for q in core.walk(tab_steps(source,i))]
            # P1-08: what the run did, told when it ends.
            self.summary=run_summary.Summary({q['id']:self.caption(q)[0] for q in steps},numbers=self.stage_numbers,
                                             kinds=run_summary.kinds_of(steps))
        except Exception as e:
            messagebox.showerror('실행 준비',report('실행 준비',e),parent=self)
            return
        for old in (self.states,self.iterations,self.run_log):
            old.clear()
        self.clear_tab_run()
        self.tab_status.update((index,'감시 중') for index in indices)
        self.current=None
        self.log=[]
        if diagnostics.ENABLED:
            self.diagnostics.pack(side='right',padx=(0,10),before=self.status)
        self.record_dirty=True
        if self.settings['mouse_mode']=='manual':
            self.event('log','마우스 · 노드마다 따로 (실제 마우스는 드래그할 때만 움직임)')
        self.last_wait_state=None
        self.last_completed_step=None
        self.last_error,self.failed_at='',None
        self.run_status='시작 중'
        self.cycle_caption=''
        self.pause_button.set(text='일시정지',state='disabled')
        self.status.configure(text=self.run_status)
        self.show_begin()
        try:
            self.update_capture_exclusion(True)
            self.step_aside()
            self.after(70,self.start_runner)
        except (OSError,RuntimeError,tk.TclError) as error:
            self.fail_run_start(error)

    def step_aside(self):
        """The window as the settings say, and what lay in front of it before gets the keys."""
        if self.settings['hide_while_running'] or not self.settings['keep_window']:
            front_window.hand_back()        # first: a window made small stays in front for Windows, and got the keys (12-27)
        if not (self.settings['hide_while_running'] and self.hide_to_tray()) and not self.settings['keep_window']:
            self.iconify()

    def start_runner(self):
        runner=self.runner
        if runner.cancel.is_set():
            if isinstance(runner,ParallelRun):
                runner.close()
            self.event('state','정지됨')
            self.event('done',None)
            return

        def execute():
            self.queue.put(('run_started',None))
            corner=None
            if self.settings.get('corner_stop'):
                from corner_stop import CornerStop
                corner=CornerStop(lambda:(self.stop_at_once(runner),self.queue.put(('corner_stop',None)))).start()
            try:
                runner.run()
            finally:
                if corner is not None:
                    corner.close()

        try:
            threading.Thread(target=execute,daemon=True).start()
        except (OSError,RuntimeError) as error:
            self.fail_run_start(error)

    def fail_run_start(self,error):
        if isinstance(self.runner,ParallelRun):
            self.runner.close()
        self.last_error=f'실행 시작 실패 · {report("실행 시작",error)}'
        self.event('log',self.last_error)
        self.event('state','오류')
        self.event('done',None)

    record_by_button=False
    held_states=frozenset()       # the steps a pause holds: of nodes there are several

    def pause(self):
        if self.runner and self.run_status in ('실행 중','일시정지') and not self.runner.cancel.is_set():
            paused=not self.runner.paused.is_set()
            (self.runner.paused.set if paused else self.runner.paused.clear)()
            self.pause_button.set(text='이어서 하기' if paused else '일시정지')
            for uid in {uid for uid,state in self.states.items() if state[0]=='running'}|{self.current}-{None} if paused else self.held_states|{self.current}-{None}:
                self.set_state(uid,'paused' if paused else 'running','일시정지' if paused else '실행 중')
                self.held_states=self.held_states|{uid} if paused else self.held_states
            if not paused:
                self.held_states=frozenset()
            if self.current:
                if paused:
                    self.keep_record('hold',self.current,'일시정지')
            self.run_status='일시정지' if paused else '실행 중'
            self.say(self.run_status)

    def show_fail_pause(self):
        """T09 S3: a step that failed paused the run; the window says so and
        the button resumes it (it said '일시정지' and a press resumed input)."""
        if not self.runner or not self.runner.paused.is_set() or self.runner.cancel.is_set():
            return
        self.pause_button.set(text='이어서 하기')
        if self.current:
            self.set_state(self.current,'paused','실패해서 일시정지')
            self.keep_record('hold',self.current,'실패해서 일시정지')
        self.run_status='일시정지'
        self.say('단계가 실패해 잠시 멈췄어요 · ‘이어서 하기’를 누르면 다음 단계부터 계속해요.','warn')

    def stop(self,reason='창의 정지 버튼'):
        if self.busy and self.busy_stop:
            self.busy_stop()
        runner=self.runner
        if runner and (not runner.cancel.is_set() or getattr(runner,'stopped_at_once',False)):
            runner.stopped_at_once=False
            self.event('log',f'{reason} · 정지 요청')
            runner.cancel.set()

    def stop_at_once(self,runner=None):
        """From the stop key or the screen corner (their own threads): the run
        stops now, not after the window's queue reaches the request (12-22,
        T60: a busy queue let inputs out after the key). The log follows."""
        runner=runner or self.runner
        if runner is not None and not runner.cancel.is_set():
            runner.stopped_at_once=True
            runner.cancel.set()

    def dry_mark(self,x,y,size=27,ms=700):
        """Dry run: a red cross where the input would have gone, for a moment.
        It is kept out of screen captures, so the search never sees it."""
        mark=tk.Toplevel(self)
        mark.overrideredirect(True)
        mark.attributes('-topmost',True)
        mark.attributes('-transparentcolor','#010101')
        mark.geometry(f'{size}x{size}+{x-size//2}+{y-size//2}')
        canvas=tk.Canvas(mark,width=size,height=size,bg='#010101',highlightthickness=0)
        canvas.pack()
        mid=size//2
        canvas.create_line(0,mid,size,mid,fill='#e11d48',width=3)
        canvas.create_line(mid,0,mid,size,fill='#e11d48',width=3)
        canvas.create_oval(mid-6,mid-6,mid+6,mid+6,outline='#e11d48',width=2)
        try:
            exclude(mark)
        except Exception:
            pass
        mark.after(ms,mark.destroy)

    def run_elapsed(self):
        clock=getattr(self,'run_clock',None)
        if clock is None or self.runner is None:
            return ''
        sec=int(time.monotonic()-clock)
        return f' · {sec//60}:{sec%60:02d}'

    def run_says(self,words):
        """The status of a run: what it does and, going on by itself, how long it has run."""
        self.run_words=words
        self.run_told=words+self.run_elapsed()
        self.status.configure(text=self.run_told)

    def tick_run(self):
        """The time goes on while nothing is reported (a watched image may not come for minutes)."""
        if self.runner is not None and self.run_words and self.status.cget('text')==self.run_told!=self.run_words+self.run_elapsed():
            self.run_says(self.run_words)

    def next_caption(self,uid):
        """' → 다음 4. …': the step that runs after this one when it ends
        normally (the next step that is on, or the loop's start again)."""
        try:
            entries=em.index(tab_steps(self.project,getattr(self.runner,'tab_index',self.active_tab)))
            e=entries.get(uid)
            while e is not None:
                after=[c for c in e.items[e.pos+1:] if c['enabled']]
                if after:
                    nxt=after[0]
                    return f' → 다음 {self.stage_numbers.get(nxt["id"],"")}. {self.caption(nxt)[0]}'
                if e.parent is None:
                    if self.project.get('workflow_repeats',1)==1 or self.tab_options.get('board'):
                        return ' → 다음 없음(끝)'
                    first=next((c for c in e.items if c['enabled']),None)      # the whole macro again
                    return f' → 다음 반복이면 {self.stage_numbers.get(first["id"],"")}. {self.caption(first)[0]}' if first else ''
                if e.parent['kind']=='loop' and e.branch=='children':
                    first=next((c for c in e.items if c['enabled']),None)
                    return f' → 다음 반복이면 {self.stage_numbers.get(first["id"],"")}. {self.caption(first)[0]}' if first else ''
                e=entries.get(e.parent['id'])
        except Exception:
            return ''
        return ''

    def event(self,kind,value,counted=False):
        """counted: passed on by tab_run_event, the summary has had it (12-26: every step of a run was counted twice)."""
        if kind=='mouse' or (kind in ('tab_event','single_tab_event') and value[1]=='mouse'):
            mouse_overlay.event(self,value if kind=='mouse' else value[2])
            return
        summary=getattr(self,'summary',None)
        if summary is not None and self.runner is not None and not counted:
            if kind=='single_tab_event':
                summary.feed(value[1],value[2])
            elif kind!='log' or not str(value).startswith('실행 전 안내'):
                summary.feed(kind,value)
        if kind=='corner_stop':
            self.stop('마우스를 화면 모서리로 옮김')
            return
        if kind=='dry_mark':
            self.dry_mark(*value)
            return
        if self.extra_event(kind,value):
            return
        if kind=='fail_pause' or (kind in ('tab_event','single_tab_event') and value[1]=='fail_pause'):
            self.show_fail_pause()
        if kind in ('tab_event','single_tab_event'):
            self.tab_run_event(*value)
            if kind=='single_tab_event' and value[1]=='state':
                self.run_status=value[2]
        elif kind=='run_started':
            self.run_status='실행 중'
            self.run_clock=time.monotonic()
            if not self.runner.cancel.is_set():
                self.pause_button.set(state='normal')
                label=f'실행 중 · {self.hotkey_name("stop")} 정지' if self.hotkeys is not None else '실행 중'
                self.status.configure(text=label)
        elif kind=='input_blocked':
            message='Image Macro 창이 누를 곳을 가리고 있어요. 창을 작게 내리면 이어서 해요.'
            self.say(message,'warn')
            self.keep_record('hold',None,message)
            self.event('log',message)
        elif kind=='input_clear' and self.runner and not self.runner.paused.is_set() and not self.runner.cancel.is_set():
            self.status.configure(text='실행 중 · 기다리던 입력을 이어서 해요')
        elif kind=='record_end_request':
            if self.recorder:
                self.toggle_record()
        elif kind=='record_finished':
            self.recorder=None
            self.record_stopping=False
            self.record_overlay.destroy()
            self.deiconify()
            left=self.record_left_out
            if self.making is not None and left:
                self.making.note=' 마우스는 빼고 키만 넣었어요.'
            self.status.configure(text=f'녹화를 끝냈어요 · 단계 {self.record_added}개 추가' if self.record_added
                                  else '키보드 노드에는 키만 넣어요. 마우스는 기록하지 않았어요.' if left else '녹화된 행동이 없어요.')
            self.settle_recording()
            self.render()
            self.reveal(self.main_selected())
        elif kind=='waiting':
            uid,seconds,status,reason=value
            # Only the step's progress is shown; recognition reasons stay internal.
            labels={'rearm':'첫 이미지가 사라지길 기다리는 중','target_unavailable':'누를 창이 보이기를 기다리는 중',
                    'disappearing':'사라짐 확인 중','board':'화면을 지켜보는 중','board_rearm':'다음에 다시 할 때를 기다리는 중',
                    'snap':'화면이 멈추기를 기다리는 중','ambiguous':'비슷한 곳이 여러 개라 누르지 않고 기다리는 중'}
            label=labels.get(status,'이미지 찾는 중')
            # A watched node counts no seconds of its own: '0초' would stand there for minutes.
            detail=label if status in ('board','board_rearm') else f'{label} · {seconds}초'
            self.set_state(uid,'running',detail)
            name=self.caption(self.locate(uid)[2])[0]
            if self.last_wait_state!=(uid,status):
                self.last_wait_state=(uid,status)
                self.keep_record('wait',uid,label)
                self.event('log',f'{self.cycle_caption}{self.stage_numbers[uid]}단계 · {name} · {label}')
            self.run_says(f'{self.cycle_caption}현재 {self.stage_numbers[uid]}. {name} · {detail}')
        elif kind=='workflow_iteration':
            n,total=value
            self.cycle_caption=f'전체 {n}/{total}회 · ' if total else f'전체 {n}번째 · '
            self.to_paint|=set(self.states)
            self.states.clear()
        elif kind=='image_iteration':
            uid,iteration=value
            self.set_state(uid,'running',f'{iteration}회째 반복 중')
            self.event('log',f'{self.stage_numbers[uid]}단계 · {iteration}회째 반복 중')
        elif kind=='stop':
            self.stop(value or '창의 정지 버튼')
        elif kind=='record_row':
            self.record_row(*value)
        elif kind=='log':
            self.log.append(f'[{time.strftime("%H:%M:%S")}] {value}')
            if len(self.log)>2000:
                del self.log[:500]
        elif kind=='active':
            self.last_wait_state=None
            if self.current is not None:
                self.to_paint.add(self.current)
            self.current=value
            s=self.locate(value)[2]
            detail='이미지 찾는 중' if s['kind'] in ('image','find','wait','condition') else '실행 중'
            self.set_state(value,'running',detail)
            n=self.stage_numbers[value]
            # P0-04: where it is, what comes next and how long it has run.
            self.run_says(f'{self.cycle_caption}현재 {n}. {self.caption(s)[0]} · {detail}{self.next_caption(value)}')
            self.follow(value)
        elif kind=='step_done':
            self.last_completed_step=(time.strftime('%H:%M:%S'),self.stage_numbers[value],
                                      self.caption(self.locate(value)[2])[0])
            self.step_over(value)
            self.keep_record('done',value,'완료')
        elif kind=='seen':
            self.found_step(value)
        elif kind=='step_skipped':
            self.set_state(value,'stopped','동작 건너뜀')
        elif kind=='step_error':
            uid,error=value
            self.set_state(uid,'error','! 실패')
            n=self.stage_numbers[uid]
            self.keep_record('error',uid,str(error))
            self.failed_at=uid
            self.say(f'{n}단계 · {error}','warn')
            self.last_error=f'{n}단계 · {error}'
        elif kind=='combo':
            orig,_,verdict=value
            uid=orig.split(':')[0]
            if uid in self.stage_numbers:
                word={'true':'조건 맞음','hold':'조건 유지 확인 중','order':'차례로 나타나는지 보는 중'}.get(verdict,'조건 확인 중')
                self.set_state(uid,'running',word)
                if self.current==uid or orig.endswith(':end'):
                    self.run_says(f'{self.cycle_caption}현재 {self.stage_numbers[uid]}. {self.caption(self.locate(uid)[2])[0]} · {word}')
        elif kind=='iteration':
            uid,a,b=value
            # P0-04: 반복 2/10, or the round number when it has no count.
            self.set_state(uid,'running',em.round_words(a,b))
            loop=self.locate(uid)[2]
            for s in core.walk(loop['children']):
                if self.states.pop(s['id'],None):
                    self.to_paint.add(s['id'])
        elif kind=='state':
            self.run_status=value
        elif kind=='done':
            completed=self.last_completed_step
            detail=f' · 마지막 성공 {completed[0]} · {completed[1]}단계 {completed[2]}' if completed else ''
            self.event('log',f'{self.cycle_caption}실행 종료 · {self.run_status}{detail}')
            self.last_runner=self.runner
            self.runner=None
            self.mice.clear()
            # T84: the shared preparations of the last screens (RGB, gray,
            # maps; 45-180 MB) are not kept for a run that ended.
            from frame_hub import HUB
            HUB.clear()
            for index,state in self.tab_status.items():
                if state in ('감시 중','동작 중'):
                    self.tab_status[index]=self.run_status
            self.update_capture_exclusion(False)
            self.nothing_runs(self.run_status!='완료')
            if summary is not None and self.run_status=='오류' and not self.last_error and summary.fatal:
                self.last_error=summary.fatal        # stopped outside any step's own failure (the screen it may use)
            told=None
            if summary is not None:
                told=summary.text(paused_seconds=getattr(self.last_runner,'paused_time',None))
                for line in told.splitlines():
                    self.event('log','실행 결과 · '+line)
                self.notices.show(told.splitlines()[0] if told else self.run_status,
                                  {'완료':'done','오류':'error'}.get(self.run_status,'info'))
                self.summary=None
            if self.run_status=='오류':
                # P1-02: shown again without taking the focus.
                if self.state()!='normal':
                    self.deiconify()
            with held(self):     # the left, the list and the right one after another took .2 s (12-26)
                self.show_end(told)

    def show_end(self,told):
        if told is not None:
            self.show_result(told.splitlines()[0] if told else self.run_status)
        self.keep_record({'완료':'done','오류':'error'}.get(self.run_status,'stopped'),None,f'실행 종료 · {self.run_status}')
        self.status.configure(text=(self.last_error or self.run_status) if self.run_status=='오류' else self.run_status)
        self.render()

    def write_recovery(self,snapshot=None):
        """P0-05: the recovery copy (of snapshot, or of the work as it is), written off the
        window's thread. The project file itself is never touched."""
        snapshot,original=snapshot or copy.deepcopy(self.project),self.path
        ticket=self.recovery.ticket(original)     # T85: dropped if cleared meanwhile
        def write():
            if self.recovery.write(snapshot,original,ticket=ticket,owned=True) is None and self.recovery.last_error:
                self.queue.put(('log','자동 복구본 저장 실패 · '+self.recovery.last_error))
        threading.Thread(target=write,daemon=True,name='autosave').start()

    def drop_recovery(self,path=None):
        try:
            self.recovery.clear(path if path is not None else self.path)
        except Exception:
            pass
        self.autosave_wait.saved()

    def open_recovery(self,item):
        """Opens a recovery copy as an unsaved, unnamed work: saving asks for
        a name, so the original is never overwritten without a choice."""
        if not (self.editable() and self.abandon()):
            return
        try:
            project=core.load(Path(item['path']))
        except Exception as e:
            messagebox.showerror('복구본을 열 수 없음',public_message(e),parent=self)
            return
        self.project,self.path=project,None
        self.reset()
        self.dirty=True
        self.update_header()
        if self.recovery.write(self.project,None):      # kept under this session before the old copies go
            self.recovery.discard_work(item['path'])
        name=Path(item['original']).name if item.get('original') else '이름 없는 작업'
        self.status.configure(text=f'자동 복구본으로 열었어요 ({name}) · 저장하면 새 이름을 물어봐요.')

    def poll(self):
        try:
            self.polls=getattr(self,'polls',0)+1
            front_window.look()
            self.tidy.turn()
            self.let_go.turn()
            self.press_behind.turn()
            if self.polls%33==0:
                self.check_open_request()
                self.check_schedules()
            if self.polls%8==0:
                self.tick_run()
            if self.autosave_wait.due() and self.dirty:
                self.autosave_now()
            for _ in range(160):
                try:
                    kind,value=self.queue.get_nowait()
                except queue.Empty:
                    break
                self.event(kind,value)
            self.flush_paint()
        finally:
            if not self.destroying:
                self.after(30,self.poll)

    def check_open_request(self):
        """Another start of the app asked this window to open a project."""
        import single_instance
        request=single_instance.take_request()
        if request is not None:
            self.show_window()
            if request!=single_instance.SHOW:
                self.asked_to_open=request
                if not self.can_open_asked():
                    self.refuse(f'‘{request.name}’ 파일은 지금 하는 일이 끝나면 열어요.')
        request=getattr(self,'asked_to_open',None)
        if request is not None and self.can_open_asked():
            self.asked_to_open=None
            if self.abandon():
                self.read(request)

    def can_open_asked(self):
        """Not under a run, a recording or an open window: what is set there would go into the other work (T132)."""
        return self.editable() and self.grab_current() is None

    def seen_frame(self):
        """(runner, the last screen it read) of the work shown."""
        runner=self.runner or getattr(self,'last_runner',None)
        if isinstance(runner,ParallelRun):
            runner=runner.runners.get(self.active_tab)
        elif getattr(runner,'tab_index',self.active_tab)!=self.active_tab:
            runner=None
        return runner,getattr(runner,'last_frame',None)

    def show_frame(self):
        runner,frame=self.seen_frame()
        if frame is None:
            messagebox.showinfo('읽은 화면','표시할 캡처 화면이 없어요.',parent=self)
            return
        if self.runner and not self.runner.paused.is_set():
            self.pause()
        from PIL import ImageDraw
        preview=frame.copy()
        result=getattr(runner,'last_detection',{})
        if result.get('box'):
            x,y,w,h=result['box']
            ox,oy=runner.last_origin
            ImageDraw.Draw(preview).rectangle((x-ox,y-oy,x-ox+w,y-oy+h),outline='#ffb000',width=5)
        preview.thumbnail((900,570))
        win=drawn_first(tk.Toplevel(self))
        win.title('프로그램이 읽은 화면')
        if self.runner:
            win.transient(self)
            win.grab_set()
        photo=ImageTk.PhotoImage(preview)
        shown=tk.Label(win,image=photo)
        shown.photo=photo
        shown.pack()
        caption='노란 상자가 찾은 위치예요.' if result.get('found') else '이 화면에서는 이미지를 찾지 못했어요.'
        tk.Label(win,text=caption,padx=12,pady=8).pack()

    def add_alternate(self,s):
        def picked(image,roi):
            def fn():
                step=self.step_of(s['id'])[1]
                uid=self.asset(image,(self.project['images'].get(step['image'],{}).get('name') or '이미지')+' · 다른 모양',roi,keep=False)
                step['alternates']=[*step.get('alternates',[]),uid][:8]
            self.edit(fn)
        select_screen(self,'image',picked)

    def set_anchor(self,s):
        """The user selects a landmark (a name, a label) next to the target.
        The target closest to it on that same screen fixes the offset."""
        from anchor_setup import locate_near
        def picked(image,roi):
            selection=getattr(self,'last_selection',None)
            target=self.project['images'].get(s['image'])
            if not selection or tuple(selection['rect'])!=tuple(roi) or not target:
                messagebox.showerror('기준점 지정','기준점을 다시 선택하세요.',parent=self)
                return
            point=locate_near(selection,core.decode_image(target['data']),target.get('dpi',96),s)
            if point is None:
                messagebox.showinfo('기준점 지정','기준점 근처에서 이미지를 찾지 못했어요.\n'
                                    '찾을 이미지 바로 옆의 글자나 아이콘을 선택하세요.',parent=self)
                return
            x,y,w,h=roi
            def fn():
                uid=self.asset(image,'기준점',roi,keep=False)
                self.step_of(s['id'])[1]['anchor']=dict(image=uid,dx=point[0]-(x+w/2),dy=point[1]-(y+h/2))
            self.edit(fn)
        select_screen(self,'image',picked)

    def show_test_result(self,outcome):
        from PIL import ImageDraw
        win,body,foot=dialogs.form(self,'지금 화면에서 찾아보기')
        result=outcome.get('result') or {}
        frame=outcome.get('frame')
        if frame is not None:
            preview=frame.copy()
            if result.get('box'):
                x,y,w,h=result['box']
                ox,oy=outcome['origin']
                pad=max(4,min(w,h)//4)
                ImageDraw.Draw(preview).rectangle((x-ox-pad,y-oy-pad,x-ox+w+pad,y-oy+h+pad),
                                                  outline='#ffb000',width=max(4,preview.width//400))
            preview.thumbnail((900,560))
            photo=ImageTk.PhotoImage(preview,master=win)
            shown=tk.Label(body,image=photo,bg=t.WHITE)
            shown.photo=photo
            shown.pack(anchor='w')
        status=result.get('status')
        if 'error' in outcome:
            text='화면을 읽을 수 없어요. 찾을 이미지가 있는 창이 열려 있는지 확인하세요.'
        elif result.get('found'):
            text='노란 상자 위치에서 찾았어요. 클릭은 하지 않았어요.'
        elif status=='ambiguous':
            text='비슷한 곳이 여러 개라 한 곳을 고르지 못했어요. ‘찾을 범위’를 창 하나나 그린 곳으로 좁혀 보세요.'
        else:
            text='이 화면에서는 찾지 못했어요.'
        dialogs.words(body,text,wrap=560,pady=(t.px(10),0))
        dialogs.buttons(win,foot,'닫기',win.destroy,close=None)

    def show_log(self):
        win,body,foot=dialogs.form(self,'실행 기록')
        win.grab_release()          # it may stay open beside the work
        win.geometry(f'{t.px(680)}x{t.px(460)}')
        bar=t.Bar(body,lambda *a:text.yview(*a))
        bar.pack(side='right',fill='y')
        text=tk.Text(body,wrap='word',bd=0,highlightthickness=0,font=t.font(14),fg=t.INK,bg=t.WHITE,spacing1=t.px(3),spacing3=t.px(3),
                     yscrollcommand=bar.set)
        text.pack(fill='both',expand=True)
        text.insert('1.0','\n'.join(self.log) or '실행 기록이 없어요.')
        text.configure(state='disabled')
        dialogs.buttons(win,foot,'닫기',win.destroy,close=None)


def self_check(path):
    """Installation check without opening a window: --self-check <file>."""
    import json, numpy as np, text_ocr
    from recognition_features import Model
    from recognition_text import template_text
    sample=Image.new('RGB',(90,40),(40,110,200))
    from PIL import ImageDraw, ImageFont
    try:
        font=ImageFont.truetype('malgunbd.ttf',18)
    except OSError:
        font=ImageFont.load_default()
    ImageDraw.Draw(sample).text((18,8),'저장',font=font,fill='white')
    import cutout_net, ui_target, word_reader
    button=np.full((80,130,3),235,np.uint8)             # the same button on a light page: the networks come with the program
    button[20:60,20:110]=np.asarray(sample)
    share=cutout_net.share(button,(0,0,130,80))
    report=dict(title=APP_TITLE,ocr=text_ocr.available(),read=template_text(Model(sample)),
                controls=ui_target.available(),name=word_reader.name(np.asarray(sample)),
                cutout=share is not None and bool(share[24:56,24:106].mean()>.8>.2>share[:14].mean()))
    Path(path).write_text(json.dumps(report,ensure_ascii=False),encoding='utf-8')


def main():
    if len(sys.argv)>1 and sys.argv[1]=='--self-check':
        if len(sys.argv)>2:         # without a file for the answer there is nothing to do (12-27: the program opened and looked for a work of that name)
            self_check(sys.argv[2])
        return
    # Developer switches, not shown anywhere in the release interface:
    # --diag writes run summaries to %LOCALAPPDATA%\ImageMacro\diag,
    # --dry-run (implies --diag) runs without sending any input.
    flags={'--diag','--dry-run'}
    switches=[a for a in sys.argv[1:] if a in flags]
    sys.argv[1:]=[a for a in sys.argv[1:] if a not in flags]
    if switches:
        import diagnostics
        diagnostics.enable(dry_run='--dry-run' in switches)
        if '--dry-run' in switches:
            global APP_TITLE
            APP_TITLE+=' · 미리보기'
    import single_instance
    path=next((a for a in sys.argv[1:] if not a.startswith('--')),None)      # a switch is never a work to open
    if not single_instance.acquire():
        # Already running: show that window (and hand over the file to open).
        single_instance.request_open(path)
        single_instance.bring_forward()
        return
    import unpack_cleanup
    unpack_cleanup.clean_later()  # folders a killed one-file start left in %TEMP%
    App(path).mainloop()


if __name__=='__main__':
    main()
