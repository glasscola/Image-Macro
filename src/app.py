"""Image Macro workflow editor."""
import ctypes
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except AttributeError:
    pass

import copy
import os
from pathlib import Path
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
import uuid

from PIL import Image, ImageDraw, ImageGrab, ImageOps, ImageTk
from tkinterdnd2 import DND_FILES, TkinterDnD

import core
from error_report import log_error, public_message, report
from editor_menu import open_editor_menu
from image_files import load_image
import desktop

# Leave CPU time for the input executor while a watch runs.
import cv2
cv2.setNumThreads(2)
from recording import Recorder
from screen_ui import select_screen, exclude, root_window_at, user
from imacro_flow import validate_flow
from workflow_editor import WorkflowEditor
from macro_tabs import MAX_TABS, tab_count, tab_name, tab_project, tab_steps
from parallel_run import ParallelRun
from tab_editor import TabEditor
from app_extras import AppExtras

APP_TITLE='Image Macro v64'
CLOSE_WAIT=3.0
BG='#f0f4f9'
WHITE='#ffffff'
INK='#14253b'
MUTED='#566981'
BLUE='#244ed0'
LINE='#dae3ee'
FONT='맑은 고딕'
NAMES={'point':'클릭','drag':'드래그','key':'키 누르기','hold':'길게 누르기',
       'text':'글자 입력','scroll':'스크롤','image':'나타나면 클릭','wait':'나타날 때까지 기다리기',
       'find':'화면에서 찾기','condition':'보이는지 확인','break':'이 반복 종료','continue':'다음 반복으로',
       'stop':'실행 종료','record':'녹화','delay':'대기','click':'찾은 곳 클릭','loop':'반복',
       'value_set':'값 바꾸기','value_if':'값 조건'}
COLORS={'running':('#eaf0ff',BLUE),'done':(WHITE,'#166a50'),
        'error':('#fff0f0','#a92743'),'paused':('#fff5df','#855510'),
        'stopped':('#f2f4f7',MUTED)}


class App(AppExtras,TabEditor,WorkflowEditor,TkinterDnD.Tk):
    APP_VERSION='v64'

    def __init__(self,path=None):
        super().__init__()
        self.title(APP_TITLE)
        self.destroying=False
        icon = Path(__file__).with_name('image-macro.ico')
        self.collapsed = set()
        self.picker = None
        self.geometry('1060x720')
        self.minsize(560,480)
        self.configure(bg=BG)
        self.option_add('*Font',(FONT,10))
        self.project=core.project()
        self.path=None
        self.dirty=False
        self.undo_items=[]
        self.redo_items=[]
        self.selected=set()
        self.rows={}
        self.preview_cache={}
        self.queue=queue.Queue()
        self.runner=None
        self.recorder=None
        self.run_status=''
        self.current=None
        self.states={}
        self.iterations={}
        self.log=[]
        self.drag=None
        self.line=None
        self.hotkeys=None
        self.load_settings()
        startup_errors=[]
        try:
            if icon.is_file():
                self.iconbitmap(default=str(icon))
        except (OSError,tk.TclError) as error:
            startup_errors.append(f'창 아이콘 · {report("창 아이콘",error)}')
        self.build()
        try:
            self.start_hotkeys()
        except (OSError,RuntimeError) as error:
            startup_errors.append(f'전역 단축키 · {report("전역 단축키",error)}')
        self.after(30,self.poll)
        self.protocol('WM_DELETE_WINDOW',self.close)
        for key,fn in [('Control-s',self.save),('Control-o',self.open),
                       ('Control-z',self.undo),('Control-y',self.redo),
                       ('Control-v',self.paste),('Delete',self.delete)]:
            self.bind('<'+key+'>',lambda e,f=fn:(f(),'break')[1])
        if path:
            self.read(Path(path))
        self.render()
        if self.settings['tray_on_close'] or self.settings['hide_while_running']:
            self.start_tray()
        self.after(4000,self.check_update_later)
        if startup_errors:
            self.log.extend(startup_errors)
            self.status.configure(text='일부 보조 기능을 시작하지 못했습니다. 실행 기록을 확인하세요.')

    def button(self,parent,label,command,primary=False):
        return tk.Button(parent,text=label,command=command,padx=14,pady=7,
                         bd=0,highlightthickness=1,highlightbackground=BLUE if primary else LINE,
                         bg=BLUE if primary else WHITE,fg=WHITE if primary else INK,
                         activebackground='#1c40b3' if primary else '#ecf1fc',
                         activeforeground=WHITE if primary else INK,cursor='hand2',font=(FONT,10,'bold'))

    def build(self):
        bar=tk.Frame(self,bg=WHITE,padx=16,pady=7,highlightthickness=1,highlightbackground=LINE)
        bar.pack(fill='x')
        self.toolbar=bar
        bar.grid_columnconfigure(1,weight=1)
        settings=tk.Frame(bar,bg=WHITE)
        self.toolbar_settings=settings
        self.file_button=self.button(bar,'프로젝트  ▾',self.file_menu)
        self.file_button.grid(row=0,column=0,sticky='w',padx=(0,10))
        self.cycle_button=self.button(settings,'탭 실행 · 1회',self.choose_cycles)
        self.cycle_button.pack(side='left')
        self.scope_button=self.button(settings,'찾을 범위 · 전체',lambda:self.choose_scope([],tab=True))
        self.scope_button.pack(side='left',padx=(6,0))
        self.cycle_caption=''
        controls=tk.Frame(bar,bg=WHITE)
        controls.grid(row=0,column=2,sticky='e')
        self.toolbar_controls=controls
        self.run_button=self.button(controls,'▶  전체 실행',self.run,True)
        self.run_button.pack(side='right')
        self.stop_button=self.button(controls,'■  정지',self.stop,True)
        self.stop_button.configure(bg='#a52b46',activebackground='#842037',highlightbackground='#a52b46')
        self.pause_button=self.button(controls,'일시정지',self.pause)
        for action in (self.file_button,self.cycle_button,self.scope_button,self.run_button,self.stop_button,self.pause_button):
            action.configure(padx=11,pady=5)
        self.compact_toolbar=None
        bar.bind('<Configure>',lambda _:self.layout_toolbar())
        self.body=tk.Frame(self,bg=BG)
        self.body.pack(fill='both',expand=True,padx=18,pady=(12,0))
        head=tk.Frame(self.body,bg=BG)
        head.pack(fill='x',pady=(0,9))
        tk.Label(head,text='작업 순서',font=(FONT,17,'bold'),bg=BG,fg=INK).pack(side='left')
        self.total=tk.Label(head,bg=BG,fg=MUTED)
        self.total.pack(side='left',padx=13)
        self.record_button=self.button(head,'●  녹화 시작',self.toggle_record)
        self.build_tabs(self.body,BG,INK,BLUE)
        panel=tk.Frame(self.body,bg=WHITE,highlightthickness=1,highlightbackground=LINE)
        panel.pack(fill='both',expand=True)
        self.next_stage=tk.Frame(self.body,bg=BG)
        self.canvas=tk.Canvas(panel,bg=WHITE,highlightthickness=0)
        scroll=tk.Scrollbar(panel,orient='vertical',command=self.canvas.yview)
        scroll.pack(side='right',fill='y')
        self.canvas.pack(side='left',fill='both',expand=True)
        self.canvas.configure(yscrollcommand=scroll.set)
        self.list=tk.Frame(self.canvas,bg=WHITE)
        wid=self.canvas.create_window((0,0),window=self.list,anchor='nw')
        self.canvas.bind('<Configure>',lambda e:self.canvas.itemconfig(wid,width=e.width))
        self.list.bind('<Configure>',lambda e:self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.bind_all('<MouseWheel>',self.wheel)
        self.canvas.drop_target_register(DND_FILES)
        self.canvas.dnd_bind('<<Drop>>',self.drop)
        self.list.drop_target_register(DND_FILES)
        self.list.dnd_bind('<<Drop>>',self.drop)
        foot=tk.Frame(self,bg=BG,padx=18,pady=6)
        foot.pack(fill='x',side='bottom',before=self.body)
        self.status_bar=foot
        self.status=tk.Label(foot,bg=BG,fg=MUTED,anchor='w',text='준비',width=1)
        self.logs=self.button(foot,'실행 기록',self.show_log)
        self.logs.configure(padx=8,pady=3)
        self.logs.pack(side='right')
        self.diagnostics=tk.Label(foot,text='읽은 화면',fg=BLUE,bg=BG,cursor='hand2')
        self.diagnostics.bind('<Button-1>',lambda _:self.show_frame())
        self.status.pack(side='left',fill='x',expand=True,padx=(0,10))
        self.status.bind('<Configure>',lambda e:e.widget.configure(wraplength=max(100,e.width-3)))
        # Desktop file drops resolve against the visible row under the pointer.
        self.drop_widgets=(self.canvas,self.list)

    def wheel(self,event):
        if self.canvas.winfo_ismapped() and not self.modal_event(event):
            self.canvas.yview_scroll(-int(event.delta/120),'units')

    def modal_event(self,event):
        return event.widget.winfo_toplevel()!=self

    def editable(self):
        return not self.runner and not self.recorder

    def file_menu(self):
        if self.editable():
            open_editor_menu(self,self.file_button,[
                ('새 작업',self.new,True,False),
                ('프로젝트 열기…',self.open,True,False),
                ('저장',self.save,True,False),
                ('다른 이름으로 저장…',lambda:self.save(True),True,False),
                *self.recent_entries(),
                ('예약 실행…',self.schedule_dialog,True,bool(self.project.get('schedules'))),
                ('찾은 모양 프로젝트에 저장'+(' · 켜짐' if self.project.get('keep_learned') else ''),
                 self.toggle_keep_learned,True,bool(self.project.get('keep_learned'))),
                ('실행 기록 폴더 열기',self.open_run_folder,True,False),
                ('설정…',self.settings_dialog,True,False),
                ('새 버전 확인',lambda:self.check_update_later(True),True,False),
            ])

    def snapshot(self):
        self.undo_items.append(copy.deepcopy(self.project))
        self.undo_items=self.undo_items[-20:]
        self.redo_items.clear()
        self.dirty=True

    def undo(self):
        self.restore(self.undo_items,self.redo_items)

    def redo(self):
        self.restore(self.redo_items,self.undo_items)

    def restore(self,source,dest):
        if self.editable() and source:
            dest.append(self.project)
            self.project=source.pop()
            self.active_tab=min(self.active_tab,tab_count(self.project)-1)
            self.clear_tab_run()
            self.selected.clear()
            self.preview_cache.clear()
            self.states.clear()
            self.dirty=True
            self.render()

    def abandon(self):
        if not self.dirty:
            return True
        choice=messagebox.askyesnocancel('변경사항 저장','작업을 저장하시겠습니까?',parent=self)
        return self.save() if choice else choice is False

    def read(self,path):
        converted=[]
        recovered=None
        try:
            project=core.load(path,on_legacy_motion=converted.append)
        except Exception as e:
            project=None
            log_error('프로젝트 열기',e)
            for backup in core.backups(path):
                try:
                    candidate=core.load(backup,on_legacy_motion=converted.append)
                except Exception:
                    continue
                when=time.strftime('%Y-%m-%d %H:%M',time.localtime(backup.stat().st_mtime))
                if messagebox.askyesno('작업을 열 수 없음',f'{public_message(e)}\n\n이전에 저장한 판({when})이 있습니다. 그 판으로 열까요?',parent=self):
                    project,recovered=candidate,backup
                break
            if project is None:
                messagebox.showerror('작업을 열 수 없음',public_message(e),parent=self)
                return
        core.expand_image_clicks(project)
        had_flow=bool(project.pop('ranges',[]) or project.get('routes'))
        project.pop('routes',None)
        project.pop('repeat_enabled',None)
        self.project,self.path=project,path
        self.reset()
        self.remember_project(path)
        self.schedule_marks.clear()
        self.project_opened=True
        if recovered:
            self.dirty=True
            self.update_header()
            self.status.configure(text='이전에 저장한 판으로 열었습니다. 저장하면 현재 파일을 바꿉니다.')
        elif converted:
            self.status.configure(text=f'이전 영상 대상 {converted[0]}개를 대표 정지 이미지로 열었습니다.')
        elif had_flow:
            self.status.configure(text='이전 흐름 설정은 해제되었습니다. 각 이미지 카드에서 반복을 켤 수 있습니다.')

    def reset(self):
        self.active_tab=0
        self.clear_tab_run()
        self.collapsed.clear()
        self.status.configure(text='준비')
        self.selected.clear()
        self.preview_cache.clear()
        self.states.clear()
        self.undo_items.clear()
        self.redo_items.clear()
        self.dirty=False
        self.render()

    def new(self):
        if self.editable() and self.abandon():
            self.project,self.path=core.project(),None
            self.reset()

    def open(self):
        if self.editable() and self.abandon():
            filename=filedialog.askopenfilename(parent=self,filetypes=[('Image Macro','*.imacro.json'),('JSON','*.json')])
            if filename:
                self.read(Path(filename))

    def save(self,as_new=False):
        if not self.editable():
            return False
        path=self.path
        if not path or as_new:
            name=filedialog.asksaveasfilename(parent=self,defaultextension='.imacro.json',
                                             filetypes=[('Image Macro','*.imacro.json')])
            if not name:
                return False
            path=Path(name)
        try:
            core.save(self.project,path)
        except Exception as e:
            messagebox.showerror('저장 실패',report('저장',e),parent=self)
            return False
        self.path,self.dirty=path,False
        self.update_header()
        self.remember_project(path)
        return True

    def close(self):
        if self.settings['tray_on_close'] and not self.quitting and not self.runner and not self.recorder:
            if self.hide_to_tray():
                return
        self.quitting=False
        if self.runner:
            started=getattr(self,'closing_since',None)
            if started is None:
                self.closing_since=started=time.monotonic()
                self.stop('창 닫기')
            if time.monotonic()-started<CLOSE_WAIT:
                self.after(100,self.close)
                return
            # The run did not end (a program it waits on may be frozen):
            # let go of every key and button, then close anyway.
            self.release_run_inputs()
            log_error('창 닫기',RuntimeError(f'실행이 {CLOSE_WAIT:g}초 안에 끝나지 않아 강제로 닫음'))
            self.runner=None
            self.forced_close=True
        if self.recorder:
            self.toggle_record()
            self.after(80,self.close)
            return
        if self.abandon():
            self.save_settings()
            self.stop_tray()
            self.destroy()
            if getattr(self,'forced_close',False):
                os._exit(0)  # worker threads of the stuck run would keep the process alive
        else:
            self.closing_since=None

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
        # Disarm this interpreter's timers before widgets delete their Tcl commands.
        # Each widget still owns the cleanup of its registered commands.
        for job in self.tk.splitlist(self.tk.call('after','info')):
            self.tk.call('after','cancel',job)
        if self.hotkeys is not None:
            self.hotkeys.stop()
        super().destroy()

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

    def insertion(self):
        for uid in reversed(list(self.rows)):
            if uid in self.selected:
                items,i,_=self.locate(uid)
                return items,i+1
        items=self.tab_steps
        return items,len(items)

    def insert(self,s,at=None,snapshot=True):
        items,i=self.insertion() if at is None else at
        if snapshot:
            self.snapshot()
        items.insert(i,s)
        self.selected={s['id']}
        self.render()
        return s

    def choose_cycles(self):
        if not self.editable():
            return
        count=self.tab_options.get('workflow_repeats',1)
        reappear=self.tab_options.get('repeat_on_reappear',False)
        entries=[
            ('1회 실행',lambda:self.save_cycles(1),True,count==1),
            ('계속 반복',lambda:self.save_cycles(0),True,count==0 and not reappear),
        ]
        if sum(step['enabled'] for step in self.tab_steps)==1:
            entries.append(('다시 나타날 때만 반복',lambda:self.save_cycles(0,True),True,count==0 and reappear))
        def custom():
            n=simpledialog.askinteger('탭 실행 횟수','이 탭의 마지막 카드까지 몇 번 실행할까요?',
                                       initialvalue=3,minvalue=1,maxvalue=100000,parent=self)
            if n is not None:
                self.save_cycles(n)
        entries.append(('횟수 지정…',custom,True,count>1))
        open_editor_menu(self,self.cycle_button,entries)

    def save_cycles(self,count,reappear=False):
        self.snapshot()
        self.tab_options['workflow_repeats']=count
        self.tab_options['repeat_on_reappear']=reappear
        self.render()

    def render_transition(self, step, next_step):
        if not self.editable() or step['kind']!='image':
            return
        if next_step is None:
            count=self.project.get('workflow_repeats',1)
            text='마치면 완료' if count==1 else '마치면 01번으로 · 전체 반복'
        else:
            name=self.caption(next_step)[0]
            condition='이 이미지가 사라지면' if step.get('repeat_while_visible') else '행동이 끝나면'
            if step.get('repeat_while_visible') and next_step['kind']=='image' and step.get('advance_on_next'):
                condition='이 이미지가 사라지거나 다음 이미지가 보이면'
            text=f'{condition} → {self.top_numbers[next_step["id"]]+1:02} {name}'
        row=tk.Frame(self.list,bg=WHITE)
        row.pack(fill='x',padx=(42,12),pady=5)
        summary=tk.Label(row,text=text,bg=WHITE,fg=MUTED,anchor='w',justify='left',width=1)
        summary.pack(fill='x')
        summary.bind('<Configure>',lambda event:summary.configure(wraplength=max(90,event.width-4)))
        if next_step and next_step['kind']=='image' and step.get('repeat_while_visible'):
            self.button(row,'다음 이미지 우선 해제' if step.get('advance_on_next') else '다음 이미지가 보이면 이동',
                        lambda:self.change(step,advance_on_next=not step.get('advance_on_next',False))).pack(anchor='w')

    def update_header(self):
        count=self.tab_options.get('workflow_repeats',1)
        display=f'{count}회' if count else '재등장마다' if self.tab_options.get('repeat_on_reappear') else '계속'
        self.cycle_button.configure(text='탭 실행 · '+display,
                                    state='normal' if self.editable() else 'disabled')
        import search_scope
        chosen=self.tab_options.get('search_scope') or {}
        scope_text={'monitor':search_scope.monitor_name(chosen.get('monitor')),'window':'창 안',
                    'rect':'그린 경계'}.get(chosen.get('kind'),'전체')
        self.scope_button.configure(text='찾을 범위 · '+scope_text,
                                    state='normal' if self.editable() else 'disabled')
        title=self.path.name.removesuffix('.imacro.json') if self.path else '프로젝트'
        if len(title)>15:
            title=title[:14]+'…'
        self.file_button.configure(text=title+('  •' if self.dirty else '')+'  ▾')
        count = len(self.tab_steps)
        self.total.configure(text=f'{count}단계' if count else '')
        self.run_button.configure(state='normal' if self.editable() and self.runnable_tabs() else 'disabled')
        self.record_button.configure(text=f'■  녹화 끝내기 · {self.hotkey_name("record_end")}' if self.recorder else '●  녹화 시작',
                                    state='disabled' if self.runner else 'normal')
        self.after_idle(self.layout_toolbar)

    def layout_toolbar(self):
        bar=self.toolbar
        settings=self.toolbar_settings
        controls=self.toolbar_controls
        inset=2*(int(bar['padx'])+int(bar['highlightthickness']))
        top_width=self.file_button.winfo_reqwidth()+controls.winfo_reqwidth()+10
        minimum=max(560,max(settings.winfo_reqwidth(),top_width)+inset)
        if self.minsize()[0]!=minimum:
            self.minsize(minimum,480)
        compact=bar.winfo_width()<settings.winfo_reqwidth()+top_width+inset+12
        if compact!=self.compact_toolbar:
            self.compact_toolbar=compact
            if compact:
                settings.grid(row=1,column=0,columnspan=3,sticky='w',pady=(8,0))
            else:
                settings.grid(row=0,column=1,columnspan=1,sticky='w',pady=0)

    def thumbnail(self,data,key,size=(58,42)):
        tag=(key,size)
        if tag not in self.preview_cache:
            try:
                image=core.decode_image(data)
                image.thumbnail(size)
                self.preview_cache[tag]=ImageTk.PhotoImage(image)
            except Exception:
                return None
        return self.preview_cache[tag]

    def caption(self,s):
        kind=s['kind']
        asset=self.project['images'].get(s['image'],{})
        title=NAMES[kind] if s['name']==core.KINDS[kind] else s['name']
        desc=''
        if kind=='image':
            title=asset.get('name') or '대상 이미지'
            wait='계속 기다림' if s.get('wait_forever') else f'최대 {s["timeout"]:g}초'
            if s['image_mode']=='once':
                wait='한 번 확인'
            if core.repeat_waits_for_image(s,self.project.get('workflow_repeats',1)==0):
                wait='반복 중 · 나타날 때까지 대기'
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
            if s['id'] in self.collapsed:
                desc+=f' · 행동 {len(s["children"])+len(s["otherwise"])}개 접힘'
        elif kind=='loop':
            title=f'{s["count"]}회 반복'
            watch=self.project['images'].get(s['watch'])
            desc=f'{watch["name"]} 표시 시 종료' if watch else ''
        elif kind=='record':
            if s['name']==core.KINDS[kind]:
                title='녹화한 동작'
            desc=s.get('window_title','') or f'입력 {len(s["events"])}개'
        elif kind in ('key','hold'):
            title=s['key'].upper()+(f' · {s["seconds"]:g}초 누름' if kind=='hold' else '')
        elif kind=='text':
            desc=s['text'].replace('\n',' ')[:70]
        elif kind=='click' and s.get('configured_target'):
            title='찾은 이미지 클릭'
            origin=self.locate(s['source'])
            image=self.project['images'].get(origin[2]['image'],{}) if origin else {}
            desc=image.get('name','원본 단계 확인')+' · '+desktop.MOUSE_BUTTON_LABELS[s['button']]+f' {s["clicks"]}회'
        elif kind=='delay':
            title=f'{s["seconds"]:g}초 대기'
        elif kind=='value_set':
            title=f'{s["var"]} {"= " if s["op"]=="set" else "+= "}{s["amount"]}'
            desc='값 정하기' if s['op']=='set' else '값 더하기 (빼려면 음수)'
        elif kind=='value_if':
            title=f'{s["var"]} 값이 {s["amount"]} {core.VALUE_TESTS[s["test"]]}이면'
            desc=f'맞을 때 {len(s["children"])}개 · 아닐 때 {len(s["otherwise"])}개'
        elif kind in ('condition','wait','find'):
            desc=asset.get('name','대상 없음')
        if s.get('before'):
            desc+=f'  ·  시작 전 {s["before"]:g}초'
        return title,desc

    def render(self):
        self.render_tabs()
        for container in (self.list,self.next_stage):
            for widget in container.winfo_children():
                widget.destroy()
        self.next_stage.pack_forget()
        self.rows={}
        self.picker=None
        self.top_numbers={s['id']:i for i,s in enumerate(self.tab_steps)}
        self.image_buttons={}
        self.visible_parent={}
        self.stage_numbers={}
        for i,step in enumerate(self.tab_steps,1):
            self.stage_numbers.update((node['id'],i) for node in core.walk([step]))
        if not self.tab_steps:
            box=tk.Frame(self.list,bg=WHITE,padx=20,pady=34)
            box.pack(fill='x')
            tk.Label(box,text='첫 대상을 선택하세요',bg=WHITE,fg=INK,font=(FONT,18,'bold')).pack()
            tk.Label(box,text='화면에서 찾을 이미지를 등록합니다.',
                     bg=WHITE,fg=MUTED,pady=8).pack()
            actions=tk.Frame(box,bg=WHITE)
            actions.pack(pady=10)
            self.button(actions,'이미지 캡처',self.capture_target,True).pack(side='left',padx=5)
            hint=tk.Label(box,text='이미지를 Ctrl+V로 붙여넣거나 여기에 끌어놓기  ·  파일 열기',
                          bg=WHITE,fg=BLUE,cursor='hand2',pady=12)
            hint.pack()
            hint.bind('<Button-1>',lambda _:self.import_images())
            for widget in (box,hint):
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind('<<Drop>>',self.drop)
            self.record_button.pack_forget()
            if self.recorder:
                self.record_button.pack(side='right')
        else:
            if self.recorder:
                self.record_button.pack(side='right')
            else:
                self.record_button.pack_forget()
            steps=self.tab_steps
            for i,step in enumerate(steps):
                self.render_rows([step])
                self.render_transition(step,steps[i+1] if i+1<len(steps) else None)
            if self.editable():
                footer=self.next_stage
                footer.pack(fill='x',side='bottom',pady=(7,0),before=self.canvas.master)
                at=(self.tab_steps,len(self.tab_steps))
                image_button=self.button(footer,'＋  다음 이미지 선택',lambda:self.capture_target(at=at),True)
                image_button.configure(padx=10,pady=5)
                image_button.pack(fill='x')
                files=self.button(footer,'파일에서 추가',lambda:self.import_images(at))
                files.configure(padx=5,pady=1,font=(FONT,9),fg=BLUE,bg=BG,highlightthickness=0)
                files.pack(anchor='e')
        self.update_header()

    def render_rows(self,items,depth=0):
        for s in items:
            uid=s['id']
            slab=tk.Frame(self.list,bg=WHITE)
            slab.pack(fill='x',padx=(12+min(depth,4)*19,12),pady=(8,0))
            row=tk.Frame(slab,padx=10,pady=8,highlightthickness=1,highlightbackground=LINE)
            row.pack(side='left',fill='x',expand=True)
            index=f'{self.top_numbers[uid]+1:02}' if not depth else '↳'
            row.grid_columnconfigure(3,weight=1)
            number=tk.Label(row,text=f'⠿ {index}',width=5,anchor='w',cursor='fleur')
            number.grid(row=0,column=1,sticky='w')
            folded=uid in self.collapsed
            is_image=s['kind']=='image'
            if s['kind'] in ('image','loop','value_if'):
                fold=self.button(row,'▸' if folded else '▾',lambda u=uid:self.toggle_fold(u))
                fold.configure(width=2,padx=2,pady=1,highlightthickness=0)
                fold.grid(row=0,column=0,padx=(0,5))
            labels=[]
            asset=self.project['images'].get(s['image'],{})
            image_data=asset.get('data') or s.get('preview')
            if image_data:
                photo=self.thumbnail(image_data,s['image'] or uid)
                if photo:
                    cover=tk.Label(row,image=photo,cursor='hand2')
                    cover.grid(row=0,column=2,padx=(0,9))
                    labels.append(cover)
            ellipsis=tk.Label(row,text='⋯',cursor='hand2',width=3,takefocus=True)
            ellipsis.grid(row=0,column=5)
            if self.editable() and not is_image:
                edit=self.button(row,'편집',lambda a=s:self.details(a))
                edit.configure(padx=7,pady=3)
                edit.grid(row=0,column=4,padx=(5,0))
            indicator=tk.Label(row,anchor='e',font=(FONT,9,'bold'))
            indicator.grid(row=1,column=4,columnspan=2,sticky='e',pady=(4,0))
            title,desc=self.caption(s)
            # width=1: the label never asks for its own width, so wrapping
            # follows the row and cannot feed back into it (endless resizing).
            label=tk.Label(row,text=title,anchor='w',justify='left',font=(FONT,11,'bold'),
                           wraplength=260,width=1)
            label.grid(row=0,column=3,sticky='ew')
            label.bind('<Configure>',lambda _=None,w=label:w.configure(wraplength=max(65,w.winfo_width()-4)))
            sub=tk.Label(row,text=desc,anchor='w',justify='left',font=(FONT,9),width=1)
            if desc:
                sub.grid(row=1,column=1,columnspan=3,sticky='ew',pady=(4,0))
                sub.bind('<Configure>',lambda _=None,w=sub:w.configure(wraplength=max(65,w.winfo_width()-4)))
            if is_image and self.editable():
                repeats=bool(s.get('repeat_while_visible'))
                repeat=self.button(row,'보이는 동안 반복 · 켜짐' if repeats else '보이는 동안 반복',
                                   lambda step=s:self.toggle_image_repeat(step),repeats)
                repeat.configure(padx=7,pady=2)
                repeat.grid(row=2,column=1,columnspan=5,sticky='w',pady=(6,0))
            self.rows[uid]=(row,number,indicator,[label,sub,ellipsis]+labels)
            self.paint(uid)
            for widget in (row,number,label,sub,*labels):
                widget.bind('<Button-1>',lambda e=None,u=uid:self.row_down(e,u) if e else None)
                if widget is number:
                    widget.bind('<B1-Motion>',self.row_motion)
                    widget.bind('<ButtonRelease-1>',self.row_up)
                widget.bind('<Double-1>',lambda _=None,a=s:self.details(a) if _ else None)
                widget.bind('<Button-3>',lambda e=None,a=s:self.context(a,e.x_root,e.y_root) if e else None)
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind('<<Drop>>',self.drop)
            ellipsis.bind('<Button-1>',lambda e=None,a=s:self.context(a,e.x_root,e.y_root) if e else None)
            ellipsis.bind('<Return>',lambda e=None,a=s:self.context(a,e.widget.winfo_rootx(),e.widget.winfo_rooty()) if e else None)
            if is_image and self.editable():
                for target in (label,*labels):
                    target.configure(cursor='hand2',takefocus=True)
                    target.bind('<Button-1>',lambda e=None,a=s:self.target_card_click(e,a) if e else None)
                    target.bind('<Double-1>',lambda _=None:'break')
                    target.bind('<Return>',lambda _=None,a=s:self.details(a) if _ else None)
            if folded:
                for branch in ('children','otherwise'):
                    for child in core.walk(s[branch]):
                        self.visible_parent[child['id']]=uid
                self.paint(uid)
                continue
            if s['children']:
                self.render_rows(s['children'],depth+1)
            if self.editable() and s['kind'] in ('image','loop','value_if'):
                self.action_footer(s,depth)
            if s['otherwise']:
                tk.Label(self.list,text='아닐 때' if s['kind']=='value_if' else '못 찾았을 때',bg=WHITE,fg=MUTED,anchor='w').pack(
                    fill='x',padx=25+(depth+1)*26,pady=(8,0))
                self.render_rows(s['otherwise'],depth+1)

    def action_footer(self, step, depth):
        footer=tk.Frame(self.list,bg=WHITE,highlightthickness=0)
        footer.pack(fill='x',padx=(42+min(depth,4)*19,12),pady=(4,8))
        if step['kind'] in ('loop','value_if'):
            at=(step['children'],len(step['children']))
            self.button(footer,'＋ 반복 안에 단계 추가' if step['kind']=='loop' else '＋ 맞을 때 단계 추가',lambda:self.show_picker(footer,at=at,stages=True)).pack(anchor='w')
            return
        button=self.button(footer,'＋ 행동 추가',lambda:self.show_picker(footer,step))
        button.pack(anchor='w')
        self.image_buttons[step['id']]=button

    def target_card_click(self,event,step):
        if event.state&5:
            self.row_down(event,step['id'])
        else:
            self.details(step)

    def toggle_fold(self, uid):
        if uid in self.collapsed:
            self.collapsed.remove(uid)
        else:
            self.collapsed.add(uid)
        self.render()
        if self.selected - self.rows.keys():
            self.selected.intersection_update(self.rows)
            self.selected.add(uid)
            self.paint(uid)

    def toggle_image_repeat(self, step):
        if self.editable():
            on=not step.get('repeat_while_visible',False)
            self.change(step,repeat_while_visible=on)
            message='이미지가 보이는 동안 이 카드의 행동을 반복합니다.' if on else '이미지를 찾으면 이 카드의 행동을 한 번 실행합니다.'
            self.status.configure(text=message)

    def paint(self,uid):
        row,number,status,labels=self.rows[uid]
        state,detail=self.states.get(uid,('',''))
        if uid in self.collapsed:
            for child,parent in self.visible_parent.items():
                if parent==uid and self.states.get(child,('',None))[0]=='error':
                    state,detail='error','! 행동 오류'
                    break
            else:
                current=self.visible_parent.get(self.current)
                if current==uid and state!='running':
                    child_state,_=self.states.get(self.current,('',''))
                    if child_state in ('running','paused'):
                        state,detail=child_state,'행동 실행 중'
        visible_current=self.visible_parent.get(self.current,self.current)
        if self.runner and state in ('running','paused') and uid!=visible_current:
            state,detail='',''
        bg,fg=COLORS.get(state,('#f3f6ff' if uid in self.selected else WHITE,INK))
        s=self.locate(uid)[2]
        if not s['enabled']:
            fg=MUTED
            detail='실행 제외'
        edge=BLUE if state in ('running','paused') else '#b6c6f1' if uid in self.selected else LINE
        row.configure(bg=bg,highlightbackground=edge)
        number.configure(bg=bg,fg=MUTED)
        status.configure(bg=bg,fg=fg,text='✓' if state=='done' else detail)
        for widget in labels:
            widget.configure(bg=bg,fg=fg)

    def row_down(self,event,uid):
        if not self.editable():
            return
        if event.state&1 and self.selected:
            order=list(self.rows)
            anchor=next(i for i in order if i in self.selected)
            a,b=sorted((order.index(anchor),order.index(uid)))
            self.selected.update(order[a:b+1])
        elif event.state&4:
            self.selected.symmetric_difference_update({uid})
        elif uid not in self.selected or len(self.selected)>1:
            self.selected={uid}
        for u in self.rows:
            self.paint(u)
        self.drag=(uid,event.y_root,None) if event.widget is self.rows[uid][1] else None

    def hit_row(self,y):
        for uid,(row,*_) in self.rows.items():
            top=row.winfo_rooty()
            if top <= y < top+row.winfo_height():
                return uid,y>=top+row.winfo_height()/2
        return None

    def row_motion(self,event):
        if not self.drag or not self.editable():
            return
        uid,start,old=self.drag
        if abs(event.y_root-start)<6 and old is None:
            return
        hit=self.hit_row(event.y_root)
        if old:
            self.paint(old[0])
        self.drag=(uid,start,hit)
        if self.line:
            self.line.destroy()
            self.line=None
        if hit:
            row=self.rows[hit[0]][0]
            ypos=row.winfo_rooty()-self.canvas.winfo_rooty()+self.canvas.canvasy(0)
            if hit[1]:
                ypos+=row.winfo_height()
            self.line=tk.Frame(self.list,bg=BLUE,height=3)
            self.line.place(x=14,y=ypos-1,relwidth=1,width=-28)
            self.line.lift()

    def row_up(self,event):
        if not self.drag:
            return
        uid,_,hit=self.drag
        self.drag=None
        if self.line:
            self.line.destroy()
            self.line=None
        if not hit or hit[0]==uid:
            return
        a,ai,s=self.locate(uid)
        b,bi,t=self.locate(hit[0])
        self.paint(hit[0])
        if a is not b:
            return
        self.snapshot()
        a.pop(ai)
        bi=b.index(t)
        b.insert(bi+int(hit[1]),s)
        try:
            validate_flow(self.project)
        except ValueError as e:
            self.undo()
            self.status.configure(text=public_message(e))
            return
        self.render()

    def add_menu(self,button=None,at=None,x=None,y=None):
        if not self.editable():
            return
        menu=tk.Menu(self,tearoff=0)
        menu.add_command(label='이미지 캡처',command=lambda:self.capture_target(at=at))
        menu.add_command(label='이미지 파일 열기…',command=lambda:self.import_images(at))
        menu.add_separator()
        for label,fn in [('화면에서 클릭 위치 찍기',lambda:self.pick_motion('point',at=at)),
                         ('화면에서 드래그 그리기',lambda:self.pick_motion('drag',at=at)),
                         ('마우스 이동 위치 찍기',lambda:self.pick_motion('point_move',at=at)),
                         ('누를 키 지정',lambda:self.key_dialog(at=at)),
                         ('문구 입력',lambda:self.text_dialog(at=at)),
                         ('잠시 기다리기',lambda:self.add_delay(at)),
                         ('값 바꾸기 (횟수 세기)',lambda:self.value_dialog('value_set',at=at)),
                         ('값 조건',lambda:self.value_dialog('value_if',at=at))]:
            menu.add_command(label=label,command=fn)
        if button:
            x=button.winfo_rootx()
            y=button.winfo_rooty()+button.winfo_height()
        menu.tk_popup(x,y)

    def context(self,s,x,y):
        if not self.editable():
            return
        uid=s['id']
        if uid not in self.selected:
            self.selected={uid}
            for u in self.rows:
                self.paint(u)
        items,i,_=self.locate(uid)
        menu=tk.Menu(self,tearoff=0)
        menu.add_command(label='편집',command=lambda:self.details(s))
        menu.add_command(label='이 아래에 추가',command=lambda:self.add_menu(at=(items,i+1),x=x,y=y))
        if s['kind']=='value_if':
            menu.add_command(label='맞을 때 단계 추가',command=lambda:self.add_menu(at=(s['children'],len(s['children'])),x=x,y=y))
            menu.add_command(label='아닐 때 단계 추가',command=lambda:self.add_menu(at=(s['otherwise'],len(s['otherwise'])),x=x,y=y))
        if s['kind']=='loop':
            menu.add_command(label='반복 안에 단계 추가',command=lambda:self.add_menu(at=(s['children'],len(s['children'])),x=x,y=y))
        if s['kind'] in ('image','condition'):
            if s['kind']=='image':
                if uid in self.image_buttons:
                    menu.add_command(label='찾았을 때 행동 추가',command=self.image_buttons[uid].invoke)
            else:
                menu.add_command(label='찾았을 때 행동 추가',command=lambda:self.add_menu(at=(s['children'],len(s['children'])),x=x,y=y))
            menu.add_command(label='못 찾았을 때 행동 추가',command=lambda:self.add_menu(at=(s['otherwise'],len(s['otherwise'])),x=x,y=y))
        if s['kind'] in ('image','wait','find','condition') and s.get('image') in self.project['images']:
            menu.add_command(label='지금 화면에서 찾아보기',command=lambda:self.test_step(s))
            if self.editable():
                looks=tk.Menu(menu,tearoff=0)
                if len(s.get('alternates',[]))<8:
                    looks.add_command(label='다른 모양 추가… (마우스를 올린 상태 등)',command=lambda:self.add_alternate(s))
                if s.get('alternates'):
                    looks.add_command(label='다른 모양 모두 지우기',command=lambda:self.change(s,alternates=[]))
                looks.add_command(label='기준점 지정… (옆에 있는 글자·아이콘)',command=lambda:self.set_anchor(s))
                if s.get('anchor'):
                    looks.add_command(label='기준점 해제',command=lambda:self.change(s,anchor=None))
                menu.add_cascade(label='찾는 방법',menu=looks)
        menu.add_command(label='이 단계 전 간격…',command=lambda:self.edit_number(s,'before','시작 전 간격 (초)',0.,3600.))
        menu.add_command(label='실행 제외' if s['enabled'] else '다시 포함',command=lambda:self.change(s,enabled=not s['enabled']))
        menu.add_separator()
        menu.add_command(label='복제',command=lambda:self.duplicate(s,items,i))
        if items is self.tab_steps:
            count=tab_count(self.project)
            choices=tk.Menu(menu,tearoff=0)
            for index in range(count):
                if index!=self.active_tab:
                    choices.add_command(label=tab_name(self.project,index),
                                        command=lambda target=index:self.move_stage_to_tab(s,target))
            if count<MAX_TABS:
                choices.add_command(label='새 탭',command=lambda:self.move_stage_to_tab(s,count))
            menu.add_cascade(label='다른 탭으로 이동',menu=choices)
        menu.add_command(label='삭제',command=self.delete)
        menu.tk_popup(x,y)

    def duplicate(self,step,items,index):
        clone=copy.deepcopy(step)
        nodes=list(core.walk([clone]))
        ids={s['id']:uuid.uuid4().hex for s in nodes}
        for node in nodes:
            node['id']=ids[node['id']]
            if node['source'] in ids:
                node['source']=ids[node['source']]
        self.insert(clone,(items,index+1))

    def change(self,s,**values):
        self.snapshot()
        s.update(values)
        self.preview_cache.clear()
        self.render()

    def delete(self):
        if self.editable() and self.selected:
            self.snapshot()
            for uid in list(self.selected):
                entry=self.locate(uid)
                if entry:
                    items,i,_=entry
                    items.pop(i)
            self.selected.clear()
            self.render()

    def asset(self,image,name,roi=None):
        if min(image.size)<4 or max(image.size)>8000:
            raise ValueError('이미지는 가로·세로 4~8,000픽셀이어야 합니다.')
        uid=uuid.uuid4().hex
        info=dict(name=name,data=core.encode_image(image))
        if roi:
            x,y,w,h=roi
            for m in desktop.monitors():
                a,b,c,d=m['rect']
                if a<=x+w/2<a+c and b<=y+h/2<b+d:
                    info.update(dpi=m['dpi'],capture_rect=list(roi))
                    break
        self.project['images'][uid]=info
        return uid

    def add_image(self,image,name='화면 대상',roi=None,at=None,replace=None,window=None,window_scope=False,control=None):
        if not self.editable():
            return
        try:
            if min(image.size)<4 or max(image.size)>8000:
                raise ValueError('이미지는 가로·세로 4~8,000픽셀이어야 합니다.')
            self.snapshot()
            uid=self.asset(image,name,roi)
            scope=dict(window=window,window_scope=bool(window and window_scope),uia=control if window else None,context=None)
            if replace:
                replace['image']=uid
                replace.update(scope)
                self.render()
                return replace
            s=core.step('image')
            s.update(image=uid,image_action='actions',wait_forever=True,**scope)
            self.default_scope(s,roi)
            self.insert(s,at,snapshot=False)
            return s
        except Exception as e:
            messagebox.showerror('이미지 추가',report('이미지 추가',e),parent=self)

    def default_scope(self,s,roi):
        """A new step searches the tab's chosen scope; without one, the
        monitor it was captured on (only with several monitors). The latter
        also looks at every monitor now and then, in case the window moved."""
        import search_scope as scope
        if scope.mode(s)=='window':
            return
        chosen=self.tab_options.get('search_scope')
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
            if roi:
                displays=desktop.monitors()
                x,y,w,h=roi
                m=scope.monitor_at(displays,x+w/2,y+h/2)
                if len(displays)>1 and m:
                    scope.apply(s,'monitor',monitor=m['device'],auto=True)
        except Exception:
            pass

    def scope_rect(self,s):
        """The step's search rectangle on the current screen (None: all)."""
        import search_scope as scope
        from window_scope import find_window, window_rect
        if scope.mode(s)=='window':
            return find_window(s['window'],desktop.bounds())
        return scope.resolve(s,desktop.bounds(),desktop.monitors(),window_rect)[0]

    def choose_scope(self,steps,tab=False):
        """Every monitor, one monitor, the window, or a drawn boundary.
        Monitor numbers show only while this is open; nothing is drawn on the
        screen afterwards."""
        import search_scope as scope
        from scope_ui import show_numbers, flash
        if not self.editable():
            return
        try:
            displays=desktop.monitors()
        except Exception:
            displays=[]
        win=self.dialog('탭 전체 찾을 범위' if tab else '찾을 범위')
        close=show_numbers(self,displays) if len(displays)>1 else (lambda:None)
        win.bind('<Destroy>',lambda event:close() if event.widget is win else None)
        box=tk.Frame(win,bg=WHITE,padx=16,pady=14)
        box.pack(fill='x')
        note=('이 탭의 모든 이미지 단계에 적용합니다. 새로 추가하는 단계도 이 범위로 시작합니다.' if tab else
              '이 범위 안에서만 찾습니다. 좁을수록 빠르고, 범위 밖의 비슷한 곳은 누르지 않습니다.')
        tk.Label(box,text=note,bg=WHITE,fg=MUTED,justify='left',wraplength=380).pack(anchor='w',pady=(0,8))
        if tab:
            chosen=self.tab_options.get('search_scope') or {}
            current=(chosen.get('kind','all'),chosen.get('monitor'))
        else:
            current=(scope.mode(steps[0]),steps[0].get('monitor'))
        def pick(kind,**values):
            win.destroy()
            if kind=='rect':
                select_screen(self,'image',lambda image,roi:self.set_scope(steps,'rect',roi=list(roi),tab=tab))
            else:
                self.set_scope(steps,kind,tab=tab,**values)
        def option(label,kind,selected,**values):
            button=self.button(box,('✓  ' if selected else '     ')+label,lambda:pick(kind,**values))
            button.configure(anchor='w')
            button.pack(fill='x',pady=3)
        option('전체 화면 (모든 모니터)','all',current[0]=='all')
        if len(displays)>1:
            for m in scope.ordered(displays):
                x,y,w,h=m['rect']
                primary=' · 주 모니터' if (x,y)==(0,0) else ''
                option(f'{scope.monitor_name(m["device"])}  ·  {w}×{h}{primary}','monitor',
                       current==('monitor',m['device']),monitor=m['device'])
        candidates=[s for s in core.walk(self.tab_steps) if s['kind'] in scope.SEARCH_KINDS] if tab else steps
        if any(s.get('window') for s in candidates):
            option('창 안에서만 (창을 옮겨도 따라감)','window',current[0]=='window')
        option('경계 직접 그리기…','rect',current[0]=='rect')
        if not tab and current[0]!='all':
            def show():
                try:
                    rect=self.scope_rect(steps[0])
                except Exception:
                    rect=None
                if rect:
                    flash(self,rect)
                else:
                    messagebox.showinfo('찾을 범위','지금 화면에서 범위를 찾을 수 없습니다. 창이 열려 있는지 확인하세요.',parent=win)
            self.button(box,'범위 보기 (1초)',show).pack(anchor='e',pady=(8,0))

    def set_scope(self,steps,kind,*,monitor=None,roi=None,tab=False):
        import search_scope as scope
        from window_scope import window_rect
        self.snapshot()
        if tab:
            steps=[s for s in core.walk(self.tab_steps) if s['kind'] in scope.SEARCH_KINDS]
            self.tab_options['search_scope']=dict(kind=kind,monitor=monitor,roi=roi)
        outside=0
        for s in steps:
            if kind=='window' and not s.get('window'):
                scope.apply(s,'all')
                continue
            base=window_rect(s['window']) if kind=='rect' and s.get('window') else None
            scope.apply(s,kind,monitor=monitor,roi=roi,window_rect=base)
            capture=self.project['images'].get(s['image'],{}).get('capture_rect')
            try:
                rect=self.scope_rect(s)
            except Exception:
                rect=None
            if capture and rect is not None and not scope.contains(rect,capture):
                outside+=1
        self.preview_cache.clear()
        self.render()
        if outside:
            messagebox.showwarning('찾을 범위',f'등록한 대상 {outside}개가 이 범위 밖에 있습니다.\n'
                                   '그 화면에서는 찾지 못할 수 있으니 범위를 다시 확인하세요.',parent=self)

    def attach_context(self,s,selection):
        """Store the surroundings found for a new capture (see auto_landmark)."""
        found=selection.get('context') if selection else None
        if not found or not s:
            return
        image,rect,point=found
        x,y,w,h=rect
        uid=self.asset(image,'주변 정보',rect)
        s['context']=dict(image=uid,dx=point[0]-(x+w/2),dy=point[1]-(y+h/2))

    def check_new_capture(self,dialog,advice,limit,selection,image,window,landmark=None):
        """Search the capture-time screen for other places like the new image."""
        import threading
        from capture_check import advice as advice_text, check_capture
        from window_scope import find_window, label as window_label
        from search_scope import contains as search_scope_contains
        outcome={}
        def work():
            try:
                rect=find_window(window,desktop.bounds()) if window else None
                regions=[dict(rect=tuple(m['rect']),dpi=m['dpi'],device=m['device'])
                         for m in selection['displays']]
                outcome['result']=check_capture(selection['frame'],selection['origin'],regions,
                                                selection['rect'],image,window_rect=rect)
                if outcome['result'] and outcome['result']['elsewhere']:
                    # Look-alikes: save the surroundings that tell this one apart.
                    from anchor_setup import auto_landmark
                    dpi=next((m['dpi'] for m in selection['displays'] if search_scope_contains(m['rect'],selection['rect'])),96)
                    selection['context']=auto_landmark(selection,image,dpi,core.step('image'))
            except Exception:
                outcome['result']=None
        worker=threading.Thread(target=work,daemon=True,name='Image Macro capture check')
        worker.start()
        def show():
            if not dialog.winfo_exists():
                return
            if worker.is_alive():
                dialog.after(80,show)
                return
            result=outcome.get('result')
            if result is None:
                advice.configure(text='')
                return
            if result['elsewhere'] and result['in_window'] is False:
                limit.set(True)
            elif result['elsewhere'] and landmark is not None:
                # Several look-alikes even inside the window: offer an anchor.
                landmark[0].set(True)
                landmark[1].pack(anchor='w',after=advice)
            advice.configure(text=advice_text(result,window_label(window)))
        dialog.after(80,show)

    def capture_target(self,at=None,replace=None):
        if self.editable():
            select_screen(self,'image',lambda im,roi:self.confirm_capture(im,roi,at,replace))

    def confirm_capture(self,image,roi,at,replace):
        dialog=self.dialog('선택한 이미지 확인')
        dialog.attributes('-topmost',True)
        width,height=image.size
        preview=image.copy()
        preview.thumbnail((420,240))
        if max(width,height)<96:
            scale=min(4,192//max(width,height))
            preview=preview.resize((width*scale,height*scale),Image.Resampling.NEAREST)
        photo=ImageTk.PhotoImage(preview,master=dialog)
        view=tk.Label(dialog,image=photo,bg=WHITE,padx=16,pady=10)
        view.photo=photo
        view.pack()
        detail=f'실제 캡처 크기  {width} × {height} 픽셀'
        if min(width,height)<24:
            detail+='\n작은 대상입니다. 구별되는 테두리나 글자도 함께 선택하면 도움이 됩니다.'
        tk.Label(dialog,text=detail,bg=WHITE,fg=INK,padx=16,pady=4,justify='left').pack(anchor='w')
        selection=getattr(self,'last_selection',None)
        if selection is None or tuple(selection['rect'])!=tuple(roi):
            selection=None
        window=selection['window'] if selection else None
        from window_scope import label as window_label
        limit=tk.BooleanVar(dialog,value=False)
        if window:
            tk.Checkbutton(dialog,text=f'‘{window_label(window)}’ 창 안에서만 찾기',variable=limit,
                           bg=WHITE,fg=INK,activebackground=WHITE,padx=12,anchor='w').pack(anchor='w')
        advice=tk.Label(dialog,text='이 화면에서 비슷한 곳을 확인하는 중…' if selection else '',
                        bg=WHITE,fg=INK,padx=16,pady=4,justify='left',wraplength=420)
        advice.pack(anchor='w')
        anchor_next=tk.BooleanVar(dialog,value=False)
        anchor_box=tk.Checkbutton(dialog,text='추가한 뒤 기준점(바로 옆 글자·아이콘) 선택하기',variable=anchor_next,
                                  bg=WHITE,fg=INK,activebackground=WHITE,padx=12,anchor='w')
        if selection:
            self.check_new_capture(dialog,advice,limit,selection,image,window,(anchor_next,anchor_box))
        controls=tk.Frame(dialog,bg=WHITE,padx=16,pady=12)
        controls.pack(fill='x')
        def confirm():
            dialog.destroy()
            added=self.add_image(image,roi=roi,at=at,replace=replace,window=window,window_scope=limit.get(),
                                 control=selection.get('control') if selection else None)
            self.attach_context(added,selection)
            if added and anchor_next.get():
                self.after(150,lambda:self.set_anchor(added))
        self.button(controls,'이 이미지 사용',confirm,True).pack(side='right')
        self.button(controls,'취소',dialog.destroy).pack(side='right',padx=6)
        dialog.bind('<Escape>',lambda _:dialog.destroy())
        dialog.bind('<Return>',lambda _:confirm())

    def image_files(self,paths,at=None,replace=None):
        for path in paths:
            try:
                image=load_image(path)
                self.add_image(image,Path(path).stem,at=at,replace=replace)
                if at:
                    at=(at[0],at[1]+1)
                if replace:
                    break
            except Exception as e:
                messagebox.showerror('이미지 열기',report('이미지 열기',e),parent=self)

    def import_images(self,at=None,replace=None):
        if self.editable():
            paths=filedialog.askopenfilenames(parent=self,filetypes=[
                ('모든 파일','*.*'),('일반 이미지','*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff *.avif *.ico *.qoi *.tga *.ppm')])
            self.image_files(paths,at,replace)

    def drop(self,event):
        if not self.editable():
            return
        hit=self.hit_row(event.y_root)
        at=None
        if hit:
            owner=next((s for s in self.tab_steps
                        if any(child['id']==hit[0] for child in core.walk([s]))),None)
            if owner:
                items=self.tab_steps
                at=(items,items.index(owner)+int(hit[1]))
        paths=self.tk.splitlist(event.data)
        if len(paths)==1 and paths[0].lower().endswith('.imacro.json'):
            if self.abandon():
                self.read(Path(paths[0]))
        else:
            self.image_files(paths,at)

    def paste(self):
        if not self.editable():
            return
        try:
            image=ImageGrab.grabclipboard()
        except OSError as e:
            self.status.configure(text=report('클립보드 이미지',e))
            return
        if isinstance(image,Image.Image):
            self.add_image(image,'붙여넣은 이미지')
        elif isinstance(image,list):
            self.image_files(image)
        else:
            self.status.configure(text='클립보드에 이미지가 없습니다. 화면에서 대상을 선택할 수도 있습니다.')

    def pick_motion(self,kind,at=None,replace=None):
        if not self.editable():
            return
        from screen_ui import attach,pointer_window

        def picked(frame,origin,points,delta=0,path=None):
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
            events=[dict(type='move',x=x,y=y,anchor=anchor,delay=0)] if kind=='point_move' else [first,last]
            if kind=='scroll':
                events=[dict(type='scroll',x=x,y=y,dx=0,dy=delta,anchor=anchor,delay=0)]
            if kind=='drag':
                path=path or [(b,.3)]
                previous=0
                moves=[]
                for point,elapsed in path:
                    moves.append(dict(type='move',x=point[0],y=point[1],
                                      anchor=attach(point,window),delay=min(5,elapsed-previous)))
                    previous=elapsed
                events[1:1]=moves
            values=dict(kind='record',name={'drag':'끌어 놓기','point_move':'마우스 이동',
                                          'scroll':f'{"아래" if delta<0 else "위"}로 {abs(delta)}칸 스크롤'}.get(kind,'왼쪽 클릭'),
                        preview=core.encode_image(preview),events=events,
                        window_title=(window or {}).get('title',''))
            if replace:
                self.change(replace,**values)
            else:
                s=core.step('record')
                s.update(values)
                self.insert(s,at)
        select_screen(self,'point' if kind=='point_move' else kind,picked)

    def key_dialog(self,at=None,replace=None):
        win=self.dialog('누를 키 지정')
        tk.Label(win,text='여기서 키 또는 키 조합을 직접 누르세요.',bg=WHITE,fg=MUTED).pack(anchor='w',padx=18,pady=12)
        label=tk.StringVar(value='키를 기다리는 중')
        tk.Label(win,textvariable=label,bg='#edf2ff',fg=BLUE,font=(FONT,16,'bold'),pady=16).pack(fill='x',padx=18)
        value=[]
        duration=tk.StringVar(value=str(replace['seconds']) if replace and replace['kind']=='hold' else '')
        options=tk.Frame(win,bg=WHITE)
        options.pack(fill='x',padx=18,pady=(9,0))
        tk.Label(options,text='길게 누를 시간 (초, 비우면 한 번 누름)',bg=WHITE,fg=MUTED).pack(side='left')
        seconds_input=tk.Entry(options,textvariable=duration,width=7)
        seconds_input.pack(side='left',padx=6)
        modifiers={'Shift_L','Shift_R','Control_L','Control_R','Alt_L','Alt_R','Win_L','Win_R'}
        names={'Return':'enter','BackSpace':'backspace','Escape':'esc','Prior':'page_up',
               'Next':'page_down','space':'space','plus':'vk:187',
               'KP_Enter':'enter','Caps_Lock':'caps_lock','Print':'print_screen',
               'Scroll_Lock':'scroll_lock','Num_Lock':'num_lock'}

        def press(e):
            if e.widget is seconds_input:
                return None
            if e.keysym in modifiers:
                return 'break'
            keys=[]
            if e.state&4: keys.append('ctrl')
            if e.state&1: keys.append('shift')
            if e.state&0x20000: keys.append('alt')
            keys.append(names.get(e.keysym,e.keysym.lower()) if len(e.keysym)==1 or e.keysym in names
                        or e.keysym.lower() in ('left','right','up','down','delete','insert','home','end','tab')
                        or (e.keysym.startswith('F') and e.keysym[1:].isdigit()) else f'vk:{e.keycode}')
            value[:]=keys
            label.set(' + '.join(keys).upper())
            return 'break'

        def done():
            if not value:
                return
            try:
                seconds=float(duration.get()) if duration.get().strip() else 0
                if not 0<=seconds<=3600:
                    raise ValueError
            except ValueError:
                messagebox.showerror('키 입력','길게 누를 시간은 0~3,600초 사이로 입력하세요.',parent=win)
                return
            win.destroy()
            kind='hold' if seconds else 'key'
            values=dict(kind=kind,name=core.KINDS[kind],key='+'.join(value),seconds=seconds)
            if replace and replace['kind']=='record':
                target=next((e['target'] for e in replace['events'] if e.get('target')),None)
                down=[dict(type='key',key=k,down=True,delay=0) for k in value]
                up=[dict(type='key',key=k,down=False,delay=0) for k in reversed(value)]
                up[0]['delay']=seconds
                if target:
                    down[0]['target']=target
                self.change(replace,events=down+up,name=label.get()+(f' · {seconds:g}초 누름' if seconds else ''))
            elif replace:
                self.change(replace,**values)
            else:
                s=core.step(kind)
                s.update(values)
                self.insert(s,at)
        self.button(win,'적용',done,True).pack(anchor='e',padx=18,pady=14)
        win.bind('<KeyPress>',press)
        win.focus_set()

    def text_dialog(self,at=None,replace=None):
        value=simpledialog.askstring('문구 입력','실행할 때 쓸 문구를 적으세요.',
                                     initialvalue=replace['text'] if replace else '',parent=self)
        if value is None:
            return
        if replace:
            self.change(replace,text=value)
        else:
            s=core.step('text')
            s['text']=value
            self.insert(s,at)

    def dialog(self,title):
        win=tk.Toplevel(self)
        win.title(title)
        win.configure(bg=WHITE)
        win.transient(self)
        win.minsize(390,80)
        win.grab_set()
        return win

    def edit_number(self,s,field,title,minvalue,maxvalue,integer=False):
        ask=simpledialog.askinteger if integer else simpledialog.askfloat
        value=ask(title,title,minvalue=minvalue,maxvalue=maxvalue,
                  initialvalue=s.get(field,minvalue),parent=self)
        if value is not None:
            self.change(s,**{field:value})

    def details(self,s):
        if not self.editable():
            return
        kind=s['kind']
        if kind in ('image','condition','wait','find'):
            self.image_details(s)
        elif kind in ('key','hold'):
            self.key_dialog(replace=s)
        elif kind=='click' and s.get('configured_target'):
            self.detected_click_details(s)
        elif kind=='text':
            self.text_dialog(replace=s)
        elif kind in ('drag','point'):
            self.pick_motion(kind,replace=s)
        elif kind=='delay':
            self.edit_number(s,'seconds','기다릴 시간 (초)',0.,3600.)
        elif kind in ('value_set','value_if'):
            self.value_dialog(kind,replace=s)
        elif kind=='scroll':
            self.edit_number(s,'scroll','스크롤 양 (아래로는 음수)',-10000,10000,True)
        elif kind=='loop':
            self.loop_details(s)
        elif kind=='record':
            self.record_details(s)
        else:
            messagebox.showinfo('단계',self.caption(s)[0],parent=self)

    def detected_click_details(self, step):
        origin=self.locate(step['source'])
        image=self.project['images'].get(origin[2]['image']) if origin else None
        if not image:
            return
        win=self.dialog('찾은 이미지 클릭')
        photo=self.thumbnail(image['data'],origin[2]['image'],(420,230))
        if photo is None:
            return
        panel=tk.Frame(win,bg=WHITE,padx=18,pady=12)
        panel.pack(fill='both',expand=True)
        tk.Label(panel,text='이미지 위에서 클릭할 지점을 찍으세요.',bg=WHITE,fg=MUTED).pack(anchor='w')
        canvas=tk.Canvas(panel,width=photo.width(),height=photo.height(),bg=WHITE,highlightthickness=0,cursor='crosshair')
        canvas.pack(anchor='w',pady=(8,0))
        canvas.photo=photo
        canvas.create_image(0,0,image=photo,anchor='nw')
        offset=list(step['offset'])
        def mark(e=None):
            width,height=max(1,photo.width()-1),max(1,photo.height()-1)
            if e:
                offset[:]=[min(1,max(0,e.x/width)),min(1,max(0,e.y/height))]
            x,y=offset[0]*width,offset[1]*height
            canvas.delete('point')
            canvas.create_oval(x-5,y-5,x+5,y+5,fill=BLUE,outline=WHITE,width=2,tags='point')
        canvas.bind('<Button-1>',mark)
        mark()
        choice=tk.StringVar(value=step['button'])
        times=tk.StringVar(value=str(step['clicks']))
        interval=tk.StringVar(value=str(step['interval']))
        row=tk.Frame(panel,bg=WHITE)
        row.pack(anchor='w',pady=10)
        for key,label in desktop.MOUSE_BUTTON_LABELS.items():
            tk.Radiobutton(row,text=label,value=key,variable=choice,bg=WHITE).pack(side='left')
        for label,value in [(' 클릭 횟수',times),(' 간격(초)',interval)]:
            tk.Label(row,text=label,bg=WHITE).pack(side='left')
            tk.Entry(row,textvariable=value,width=5).pack(side='left',padx=4)
        def save():
            try:
                n,pause=int(times.get()),float(interval.get())
                if not 1<=n<=100 or not 0<=pause<=60:
                    raise ValueError
            except ValueError:
                messagebox.showerror('이미지 클릭','횟수는 1~100회, 간격은 0~60초로 입력하세요.',parent=win)
                return
            win.destroy()
            self.change(step,offset=offset,button=choice.get(),clicks=n,interval=pause)
        self.button(panel,'적용',save,True).pack(anchor='e')

    def image_details(self,s):
        win=self.dialog('대상 설정')
        win.resizable(False,False)
        win.bind('<Escape>',lambda _:win.destroy())
        asset=self.project['images'].get(s['image'])
        panel=tk.Frame(win,bg=WHITE,padx=18,pady=16)
        panel.pack(fill='both',expand=True)
        if asset:
            image=core.decode_image(asset['data'])
            width,height=image.size
            header=tk.Frame(panel,bg=WHITE)
            header.pack(fill='x',pady=(0,15))
            photo=ImageTk.PhotoImage(ImageOps.pad(image.convert('RGB'),(108,86),
                                                  Image.Resampling.LANCZOS,color=BG),master=win)
            preview=self.button(header,'크게 보기',lambda:self.target_preview(win,image))
            preview.configure(image=photo,compound='top',padx=4,pady=4,font=(FONT,9))
            preview.photo=photo
            preview.pack(side='left',padx=(0,13))
            details=tk.Frame(header,bg=WHITE)
            details.pack(side='left',fill='x',expand=True)
            tk.Label(details,text=asset['name'],font=(FONT,12,'bold'),bg=WHITE,fg=INK,
                     wraplength=225,justify='left').pack(anchor='w',pady=(0,4))
            tk.Label(details,text=f'정지 이미지  ·  {width} × {height} px',bg=WHITE,fg=MUTED).pack(anchor='w')
        tk.Frame(panel,bg=LINE,height=1).pack(fill='x',pady=(0,12))
        tk.Label(panel,text='대상 바꾸기',font=(FONT,10,'bold'),bg=WHITE,fg=INK).pack(anchor='w',pady=(0,6))
        primary=tk.Frame(panel,bg=WHITE)
        primary.pack(fill='x')
        self.button(primary,'이미지 캡처',lambda:(win.destroy(),self.capture_target(replace=s)),True).pack(fill='x')
        controls=tk.Frame(panel,bg=WHITE)
        controls.pack(fill='x',pady=(10,0))
        more=self.button(controls,'파일·보관함에서 선택 ▾',lambda:open_editor_menu(self,more,[
            ('이미지 파일로 교체…',lambda:(win.destroy(),self.import_images(replace=s)),True,False),
            ('등록한 이미지 선택…',lambda:(win.destroy(),self.choose_asset(s,'image')),
             bool(self.project['images']),False),
        ]))
        more.configure(padx=5,pady=3,font=(FONT,9),fg=BLUE,highlightthickness=0)
        more.pack(side='left')
        settings=self.button(controls,'인식 설정…',lambda:(win.destroy(),self.advanced(s)))
        settings.configure(padx=5,pady=3,font=(FONT,9),fg=BLUE,highlightthickness=0)
        settings.pack(side='right')

    def target_preview(self,owner,image):
        win=tk.Toplevel(owner)
        win.title('대상 미리보기')
        win.transient(owner)
        win.configure(bg=WHITE,padx=12,pady=12)
        win.resizable(False,False)
        preview=ImageOps.contain(image,(520,380),Image.Resampling.LANCZOS)
        photo=ImageTk.PhotoImage(preview,master=win)
        label=tk.Label(win,image=photo,bg=WHITE)
        label.photo=photo
        label.pack()

        def close():
            win.destroy()
            owner.grab_set()
            owner.focus_set()

        button=self.button(win,'닫기',close)
        button.pack(anchor='e',pady=(8,0))
        win.protocol('WM_DELETE_WINDOW',close)
        win.bind('<Escape>',lambda _:close())
        win.grab_set()
        button.focus_set()

    def choose_asset(self,s,field):
        win=self.dialog('프로젝트 이미지 선택')
        box=tk.Frame(win,bg=WHITE,padx=12,pady=12)
        box.pack(fill='both')
        def choose(uid):
            win.destroy()
            self.change(s,**{field:uid})
        images=tk.Listbox(box,height=min(12,len(self.project['images'])),width=46,exportselection=False)
        images.pack(fill='x')
        ids=list(self.project['images'])
        for uid in ids:
            images.insert('end',self.project['images'][uid]['name'])
        def done():
            if images.curselection():
                choose(ids[images.curselection()[0]])
        images.bind('<Double-1>',lambda _:done())
        self.button(box,'선택',done,True).pack(anchor='e',pady=8)

    def advanced(self,s):
        win=self.dialog('인식 세부 설정')
        box=tk.Frame(win,bg=WHITE,padx=16,pady=16)
        box.pack(fill='x')
        def action(label,fn):
            self.button(box,label,lambda:(win.destroy(),fn())).pack(fill='x',pady=4)
        action(f'일치 기준  ·  {s["threshold"]:g}',lambda:self.edit_number(s,'threshold','일치 기준',.01,1.))
        action(f'연속 확인  ·  {s["stable"]}회',lambda:self.edit_number(s,'stable','연속 확인 횟수',1,100,True))
        color=s.get('color_match',True)
        action(f'색까지 일치  ·  {"켜짐" if color else "꺼짐 (모양만 확인)"}',
               lambda:self.change(s,color_match=not color))
        import search_scope
        action(f'찾을 범위  ·  {search_scope.label(s)}',lambda:self.choose_scope([s]))
        if s['kind'] in ('image','wait'):
            wait = ('한 번 확인' if s['image_mode']=='once' else
                    '계속 기다림' if s['wait_forever'] else f'최대 {s["timeout"]:g}초')
            action(f'대기 방식  ·  {wait}',lambda:self.choose_image_wait(s))
        failure='skip' if s['failure']=='stop' else 'stop'
        action('실패 시 다음으로' if failure=='skip' else '실패 시 실행 멈추기',lambda:self.change(s,failure=failure))

    def choose_image_wait(self,s):
        win=self.dialog('대기 방식')
        box=tk.Frame(win,bg=WHITE,padx=16,pady=14)
        box.pack(fill='x')

        def apply(**values):
            win.destroy()
            self.change(s,**values)

        def limit():
            value=simpledialog.askfloat('기다릴 시간','최대 기다림 (초)',minvalue=.1,maxvalue=3600,
                                        initialvalue=s['timeout'],parent=win)
            if value is not None:
                apply(timeout=value,wait_forever=False,image_mode='wait')

        self.button(box,'나타날 때까지 기다리기',lambda:apply(wait_forever=True,image_mode='wait')).pack(fill='x')
        self.button(box,'시간 제한 지정…',limit).pack(fill='x',pady=(6,0))
        if s['kind']=='image':
            self.button(box,'한 번만 확인',lambda:apply(image_mode='once')).pack(fill='x',pady=(6,0))

    def loop_details(self,s):
        win=self.dialog(self.caption(s)[0])
        panel=tk.Frame(win,bg=WHITE,padx=20,pady=14)
        panel.pack(fill='x')
        def action(label,fn):
            self.button(panel,label,lambda:(win.destroy(),fn())).pack(fill='x',pady=4)
        action('반복 횟수…',lambda:self.edit_number(s,'count','반복 횟수',1,100000,True))
        def assign(im,roi):
            self.snapshot()
            s.update(watch=self.asset(im,'반복을 끝낼 이미지',roi),watch_action='break')
            self.render()
        action('이 이미지가 나타나면 반복 종료',lambda:select_screen(self,'image',assign))
        if self.project['images']:
            action('등록한 이미지로 반복 종료…',lambda:self.choose_asset(s,'watch'))
        if s['watch']:
            current=s['watch_timing']
            action('이번 반복이 끝나면 확인' if current=='during' else '실행하면서 확인',
                   lambda:self.change(s,watch_timing='after' if current=='during' else 'during'))
            action('종료 이미지 제거',lambda:self.change(s,watch=''))

    def record_details(self,s):
        events=s['events']
        buttons=[e for e in events if e['type']=='mouse']
        keys=[e for e in events if e['type']=='key']
        win=self.dialog(self.caption(s)[0])
        box=tk.Frame(win,bg=WHITE,padx=18,pady=14)
        box.pack(fill='x')
        tk.Label(box,text=s.get('window_title') or '기록한 동작',bg=WHITE,fg=INK).pack(anchor='w')
        if s.get('preview'):
            photo=self.thumbnail(s['preview'],s['id'],(180,110))
            if photo:
                label=tk.Label(box,image=photo,bg=WHITE)
                label.photo=photo
                label.pack(anchor='w',pady=8)
        if any('x' in event and 'y' in event for event in events):
            self.button(box,'현재 화면에서 위치 보기',lambda:self.preview_positions(s,win)).pack(fill='x',pady=4)
        if keys and not buttons and s.get('window_title'):
            self.button(box,'키 바꾸기…',lambda:(win.destroy(),self.key_dialog(replace=s))).pack(fill='x',pady=4)
        if buttons and len(buttons)==2:
            kind='drag' if any(e['type']=='move' for e in events) else 'point'
            self.button(box,'화면에서 다시 지정',lambda:(win.destroy(),self.pick_motion(kind,replace=s))).pack(fill='x',pady=4)
            if kind=='point':
                def replacement(im,roi):
                    self.snapshot()
                    s.update(kind='image',name=core.KINDS['image'],image=self.asset(im,'클릭할 대상',roi),
                             wait_forever=True,image_action='click',
                             button=buttons[0]['button'],events=[])
                    core.expand_image_clicks(self.project)
                    self.render()
                self.button(box,'이 모양을 찾아 클릭…',lambda:(win.destroy(),select_screen(self,'image',replacement))).pack(fill='x',pady=4)
        if events and all(e['type']=='scroll' for e in events):
            def scroll_amount():
                value=simpledialog.askinteger('스크롤','스크롤 양 (아래로는 음수)',
                                              initialvalue=sum(e['dy'] for e in events),minvalue=-10000,maxvalue=10000,parent=win)
                if value is not None:
                    win.destroy()
                    changed=[dict(events[0],dy=value)]
                    self.change(s,events=changed)
            self.button(box,'스크롤 양 조정',scroll_amount).pack(fill='x',pady=4)
        if len(events)>1:
            tk.Label(box,text=f'기록된 입력 {len(events)}개 · 재생할 때 입력 순서와 간격을 사용합니다.',
                     bg=WHITE,fg=MUTED).pack(anchor='w',pady=8)

    def preview_positions(self, step, editor):
        from screen_ui import resolve
        editor.withdraw()
        self.withdraw()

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
                    draw.line(path,fill=BLUE,width=4)
                for x,y in {path[0],path[-1]}:
                    draw.ellipse((x-6,y-6,x+6,y+6),fill=BLUE,outline='white',width=2)
            except (RuntimeError,OSError) as error:
                self.deiconify()
                editor.deiconify()
                messagebox.showerror('위치 보기',report('위치 보기',error),parent=editor)
                return
            self.deiconify()
            editor.deiconify()
            win=self.dialog('클릭 위치 및 마우스 경로')
            photo=ImageTk.PhotoImage(screen)
            label=tk.Label(win,image=photo,bg=WHITE)
            label.image=photo
            label.pack(padx=14,pady=14)
            self.button(win,'닫기',win.destroy).pack(anchor='e',padx=14,pady=(0,12))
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
        if self.grab_current():
            return
        self.record_at=self.insertion() if at is None else at
        owner=next((s for s in core.walk(self.tab_steps) if s['children'] is self.record_at[0]),None)
        dest=self.caption(owner)[0] if owner else '다음 단계'
        self.record_added=0
        self.recorder=Recorder(lambda *row:self.queue.put(('record_row',row)))
        self.status.configure(text=f'●  {dest} · 녹화 중 · {self.hotkey_name("record_end")}로 종료')
        self.render()
        self.record_overlay=tk.Toplevel(self)
        self.record_overlay.title('Image Macro 녹화 중')
        self.record_overlay.attributes('-topmost',True)
        self.record_overlay.geometry('430x116+18+18')
        self.record_overlay.configure(bg=WHITE,padx=12,pady=9)
        tk.Label(self.record_overlay,text=f'●  {dest} · 녹화 중',bg=WHITE,fg='#9d2740').pack(anchor='w')
        tk.Label(self.record_overlay,text='입력할 창이나 바탕화면을 선택한 뒤 키를 누르세요.',
                 bg=WHITE,fg='#344054').pack(anchor='w')
        self.button(self.record_overlay,f'녹화 끝내기 · {self.hotkey_name("record_end")}',self.toggle_record).pack(anchor='e',pady=(4,0))
        self.record_overlay.protocol('WM_DELETE_WINDOW',self.toggle_record)
        self.iconify()

    def record_row(self,label,events,image,window_title):
        if not self.recorder:
            return
        s=core.step('record')
        before=events[0]['delay'] if self.record_added else 0
        events[0]['delay']=0
        s.update(name=label,events=events,before=before,window_title=window_title)
        if image is not None:
            from PIL import ImageDraw
            p=image.copy()
            center=(p.width//2,p.height//2)
            ImageDraw.Draw(p).ellipse((center[0]-5,center[1]-5,center[0]+5,center[1]+5),
                                     fill='#2454ff',outline='white',width=2)
            s['preview']=core.encode_image(p)
        items,at=self.record_at
        if self.record_added and before<.23 and all(e['type']=='scroll' for e in events):
            previous=items[at-1]
            old=previous['events']
            if old and previous['name']==label and previous.get('window_title')==window_title and all(e['type']=='scroll' for e in old):
                events[0]['delay']=before
                old.extend(events)
                self.render()
                return
        self.insert(s,(items,at),snapshot=self.record_added==0)
        self.record_at=(items,at+1)
        self.record_added+=1


    def runnable_tabs(self):
        return [index for index in range(tab_count(self.project))
                if any(step['enabled'] for step in tab_steps(self.project,index))]

    def run(self,current_only=False):
        indices=self.runnable_tabs()
        if current_only:
            indices=[index for index in indices if index==self.active_tab]
        if not self.editable() or not indices:
            return
        try:
            editor_handle=user.GetAncestor(self.winfo_id(),2)
            emit=lambda k,v:self.queue.put((k,v))
            options=dict(editor_at=lambda x,y:bool(editor_handle) and root_window_at(x,y)==editor_handle)
            source=copy.deepcopy(self.project)
            if len(indices)==1:
                index=indices[0]
                notify=lambda kind,value:emit(kind,value) if kind=='done' else emit('single_tab_event',(index,kind,value))
                self.runner=core.Runner(tab_project(source,index),notify,**options)
                self.runner.tab_index=index
            else:
                self.runner=ParallelRun(source,indices,emit,**options)
        except Exception as e:
            messagebox.showerror('실행 준비',report('실행 준비',e),parent=self)
            return
        self.states.clear()
        self.iterations.clear()
        self.clear_tab_run()
        self.tab_status.update((index,'감시 중') for index in indices)
        self.current=None
        self.log=[]
        self.diagnostics.pack(side='right',padx=(0,10),before=self.status)
        self.last_wait_state=None
        self.last_completed_step=None
        self.last_error=''
        self.run_status='시작 중'
        self.cycle_caption=''
        self.run_button.pack_forget()
        self.stop_button.pack(side='right')
        self.pause_button.configure(text='일시정지',state='disabled')
        self.pause_button.pack(side='right',padx=8)
        self.status.configure(text=self.run_status)
        self.render()
        try:
            self.update_capture_exclusion(True)
            if not (self.settings['hide_while_running'] and self.hide_to_tray()):
                self.iconify()
            self.after(70,self.start_runner)
        except (OSError,RuntimeError,tk.TclError) as error:
            self.fail_run_start(error)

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
            runner.run()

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

    def pause(self):
        if self.runner and self.run_status in ('실행 중','일시정지') and not self.runner.cancel.is_set():
            paused=not self.runner.paused.is_set()
            (self.runner.paused.set if paused else self.runner.paused.clear)()
            self.pause_button.configure(text='계속' if paused else '일시정지')
            if self.current:
                self.set_state(self.current,'paused' if paused else 'running','일시정지' if paused else '실행 중')
            self.run_status='일시정지' if paused else '실행 중'
            self.status.configure(text=self.run_status)

    def stop(self,reason='창의 정지 버튼'):
        if self.runner and not self.runner.cancel.is_set():
            self.event('log',f'{reason} · 정지 요청')
            self.runner.cancel.set()

    def set_state(self,uid,state,label):
        self.states[uid]=(state,label)
        if uid in self.rows:
            self.paint(uid)
        elif uid in self.visible_parent:
            self.paint(self.visible_parent[uid])

    def event(self,kind,value):
        if self.extra_event(kind,value):
            return
        if kind in ('tab_event','single_tab_event'):
            self.tab_run_event(*value)
            if kind=='single_tab_event' and value[1]=='state':
                self.run_status=value[2]
        elif kind=='run_started':
            self.run_status='실행 중'
            if not self.runner.cancel.is_set():
                self.pause_button.configure(state='normal')
                label=f'실행 중 · {self.hotkey_name("stop")} 정지' if self.hotkeys is not None else '실행 중'
                self.status.configure(text=label)
        elif kind=='input_blocked':
            message='편집기가 입력 위치를 가리고 있습니다. 창을 최소화하면 계속합니다.'
            self.status.configure(text=message)
            self.event('log',message)
        elif kind=='input_clear' and self.runner and not self.runner.paused.is_set() and not self.runner.cancel.is_set():
            self.status.configure(text='실행 중 · 대기하던 입력 계속')
        elif kind=='record_end_request':
            if self.recorder:
                self.toggle_record()
        elif kind=='record_finished':
            self.recorder=None
            self.record_stopping=False
            self.record_overlay.destroy()
            self.deiconify()
            self.status.configure(text=f'녹화 끝 · 행동 {self.record_added}개 추가' if self.record_added else '녹화된 행동이 없습니다.')
            self.render()
            if self.selected:
                row=self.rows.get(next(iter(self.selected)))
                if row:
                    self.after_idle(lambda w=row[0]:self.reveal_widget(w) if w.winfo_exists() else None)
        elif kind=='waiting':
            uid,seconds,status,reason=value
            # Only the step's progress is shown; recognition reasons stay internal.
            labels={'rearm':'첫 이미지가 사라지길 기다리는 중','target_unavailable':'대상 창 기다리는 중',
                    'disappearing':'사라짐 확인 중'}
            label=labels.get(status,'이미지 찾는 중')
            detail=f'{label} · {seconds}초'
            self.set_state(uid,'running',detail)
            name=self.caption(self.locate(uid)[2])[0]
            text=f'{self.cycle_caption}{self.stage_numbers[uid]}단계 · {name} · {detail}'
            if self.last_wait_state!=(uid,status):
                self.last_wait_state=(uid,status)
                self.event('log',f'{self.cycle_caption}{self.stage_numbers[uid]}단계 · {name} · {label}')
            self.status.configure(text=text)
        elif kind=='workflow_iteration':
            n,total=value
            self.cycle_caption=f'전체 {n}/{total}회 · ' if total else f'전체 {n}회차 · '
            changed={self.visible_parent.get(uid,uid) for uid in self.states}
            self.states.clear()
            for uid in changed.intersection(self.rows):
                self.paint(uid)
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
            previous=self.visible_parent.get(self.current,self.current)
            self.current=value
            if previous in self.rows and previous!=self.visible_parent.get(value,value):
                self.paint(previous)
            s=self.locate(value)[2]
            detail='이미지 찾는 중' if s['kind'] in ('image','find','wait','condition') else '실행 중'
            self.set_state(value,'running',detail)
            n=self.stage_numbers[value]
            msg=f'{self.cycle_caption}{n} / {len(self.top_numbers)}  ·  {self.caption(s)[0]}  ·  {detail}'
            self.status.configure(text=msg)
            if self.state()=='normal':
                row=self.rows[self.visible_parent.get(value,value)][0]
                y=row.winfo_rooty()-self.list.winfo_rooty()
                if y<self.canvas.canvasy(0) or y+row.winfo_height()>self.canvas.canvasy(self.canvas.winfo_height()):
                    self.canvas.yview_moveto(y/max(1,self.list.winfo_height()))
        elif kind=='step_done':
            self.last_completed_step=(time.strftime('%H:%M:%S'),self.stage_numbers[value],
                                      self.caption(self.locate(value)[2])[0])
            self.set_state(value,'done','✓ 완료')
        elif kind=='step_skipped':
            self.set_state(value,'stopped','동작 건너뜀')
        elif kind=='step_error':
            uid,error=value
            self.set_state(uid,'error','! 실패')
            n=self.stage_numbers[uid]
            self.status.configure(text=f'{n}단계 · {error}')
            self.last_error=f'{n}단계 · {error}'
        elif kind=='iteration':
            uid,a,b=value
            self.set_state(uid,'running',f'{a} / {b}회')
            loop=self.locate(uid)[2]
            for s in core.walk(loop['children']):
                if s['id'] in self.states:
                    self.states.pop(s['id'])
                    if s['id'] in self.rows:
                        self.paint(s['id'])
        elif kind=='state':
            self.run_status=value
        elif kind=='done':
            completed=self.last_completed_step
            detail=f' · 마지막 성공 {completed[0]} · {completed[1]}단계 {completed[2]}' if completed else ''
            self.event('log',f'{self.cycle_caption}실행 종료 · {self.run_status}{detail}')
            self.keep_run_record()
            self.keep_learned_looks(self.runner)
            self.last_runner=self.runner
            self.runner=None
            for index,state in self.tab_status.items():
                if state in ('감시 중','동작 중'):
                    self.tab_status[index]=self.run_status
            self.update_capture_exclusion(False)
            if self.run_status=='정지됨' and self.current and self.states.get(self.current,('',''))[0] in ('running','paused'):
                self.set_state(self.current,'stopped','■ 정지됨')
            if self.run_status=='오류':
                self.deiconify()
                self.lift()
                self.focus_force()
            self.pause_button.pack_forget()
            self.stop_button.pack_forget()
            self.run_button.pack(side='right')
            self.status.configure(text=(self.last_error or self.run_status) if self.run_status=='오류' else self.run_status)
            self.render()

    def poll(self):
        try:
            self.polls=getattr(self,'polls',0)+1
            if self.polls%33==0:
                self.check_open_request()
                self.check_schedules()
            for _ in range(160):
                try:
                    kind,value=self.queue.get_nowait()
                except queue.Empty:
                    break
                self.event(kind,value)
        finally:
            if not self.destroying:
                self.after(30,self.poll)

    def check_open_request(self):
        """Another start of the app asked this window to open a project."""
        import single_instance
        request=single_instance.take_request()
        if request is None:
            return
        self.show_window()
        if request!=single_instance.SHOW and self.editable() and self.abandon():
            self.read(request)

    def show_frame(self):
        runner=self.runner or getattr(self,'last_runner',None)
        if isinstance(runner,ParallelRun):
            runner=runner.runners.get(self.active_tab)
        elif getattr(runner,'tab_index',self.active_tab)!=self.active_tab:
            runner=None
        frame=getattr(runner,'last_frame',None)
        if frame is None:
            messagebox.showinfo('읽은 화면','표시할 캡처 화면이 없습니다.',parent=self)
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
        win=tk.Toplevel(self)
        win.title('프로그램이 읽은 화면')
        if self.runner:
            win.transient(self)
            win.grab_set()
        photo=ImageTk.PhotoImage(preview)
        shown=tk.Label(win,image=photo)
        shown.photo=photo
        shown.pack()
        caption='노란 상자가 찾은 위치입니다.' if result.get('found') else '이 화면에서는 대상을 찾지 못했습니다.'
        tk.Label(win,text=caption,padx=12,pady=8).pack()

    def add_alternate(self,s):
        def picked(image,roi):
            try:
                self.snapshot()
                uid=self.asset(image,(self.project['images'].get(s['image'],{}).get('name') or '대상')+' · 다른 모양',roi)
                s['alternates']=[*s.get('alternates',[]),uid][:8]
                self.render()
            except Exception as error:
                messagebox.showerror('다른 모양 추가',report('다른 모양 추가',error),parent=self)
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
                messagebox.showinfo('기준점 지정','기준점 근처에서 대상을 찾지 못했습니다.\n'
                                    '대상 바로 옆의 글자나 아이콘을 선택하세요.',parent=self)
                return
            x,y,w,h=roi
            self.snapshot()
            uid=self.asset(image,'기준점',roi)
            s['anchor']=dict(image=uid,dx=point[0]-(x+w/2),dy=point[1]-(y+h/2))
            self.render()
        select_screen(self,'image',picked)

    def test_step(self,s):
        """Search the current screen once for this step's image and show where.
        Nothing is clicked."""
        import threading, time as clock
        if self.runner:
            messagebox.showinfo('지금 화면에서 찾아보기','실행 중에는 시험할 수 없습니다.',parent=self)
            return
        outcome={}
        def work():
            try:
                runner=core.Runner(self.project,lambda *_:None,output=lambda *_:None,validated=True)
                settings=dict(core.step(s['kind']),**s)
                started=clock.perf_counter()
                outcome['result']=runner.probe(settings,budget=8)
                outcome['ms']=round((clock.perf_counter()-started)*1000)
                outcome['frame']=runner.last_frame
                outcome['origin']=runner.last_origin
            except Exception as error:
                outcome['error']=error
        def start():
            worker=threading.Thread(target=work,daemon=True,name='Image Macro step test')
            worker.start()
            def done():
                if worker.is_alive():
                    self.after(60,done)
                    return
                self.deiconify()
                self.show_test_result(outcome)
            self.after(60,done)
        self.withdraw()
        self.after(250,start)

    def show_test_result(self,outcome):
        from PIL import ImageDraw
        win=self.dialog('지금 화면에서 찾아보기')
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
            shown=tk.Label(win,image=photo,bg=WHITE)
            shown.photo=photo
            shown.pack(padx=12,pady=(12,0))
        status=result.get('status')
        if 'error' in outcome:
            text='화면을 읽을 수 없습니다. 대상 창이 열려 있는지 확인하세요.'
        elif result.get('found'):
            text=f'노란 상자 위치에서 찾았습니다 · {outcome["ms"]} ms · 클릭은 하지 않았습니다.'
        elif status=='ambiguous':
            text='비슷한 곳이 여러 개라 한 곳을 고르지 못했습니다. 영역이나 창을 지정해 보세요.'
        else:
            text='이 화면에서는 찾지 못했습니다.'
        tk.Label(win,text=text,bg=WHITE,fg=INK,padx=12,pady=10,wraplength=760,justify='left').pack(anchor='w')
        self.button(win,'닫기',win.destroy,True).pack(anchor='e',padx=12,pady=(0,12))
        win.bind('<Escape>',lambda _:win.destroy())

    def show_log(self):
        win=tk.Toplevel(self)
        win.title('실행 기록')
        win.geometry('630x390')
        text=tk.Text(win,wrap='word',padx=12,pady=12)
        text.pack(fill='both',expand=True)
        text.insert('1.0','\n'.join(self.log) or '실행 기록이 없습니다.')
        text.configure(state='disabled')
        row=tk.Frame(win)
        row.pack(fill='x',padx=10,pady=8)
        self.button(row,'파일로 내보내기…',lambda:self.export_log(win)).pack(side='right')
        self.button(row,'지난 기록 폴더',self.open_run_folder).pack(side='right',padx=(0,8))


def self_check(path):
    """Installation check without opening a window: --self-check <file>."""
    import json, text_ocr
    from recognition_features import Model
    from recognition_text import template_text
    sample=Image.new('RGB',(90,40),(40,110,200))
    from PIL import ImageDraw, ImageFont
    try:
        font=ImageFont.truetype('malgunbd.ttf',18)
    except OSError:
        font=ImageFont.load_default()
    ImageDraw.Draw(sample).text((18,8),'저장',font=font,fill='white')
    import ui_target
    report=dict(title=APP_TITLE,ocr=text_ocr.available(),read=template_text(Model(sample)),
                controls=ui_target.available())
    Path(path).write_text(json.dumps(report,ensure_ascii=False),encoding='utf-8')


def main():
    if len(sys.argv)>2 and sys.argv[1]=='--self-check':
        self_check(sys.argv[2])
        return
    import single_instance
    path=sys.argv[1] if len(sys.argv)>1 else None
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
