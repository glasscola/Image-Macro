"""Runner part (K01): Inputs: pressing, releasing, the input gate and recorded gestures.

These methods are written here but run with core's module namespace (see
core._adopt), so they see core's names exactly as before, including names
that tests or the app replace on core at run time.
"""


class InputMixin:
    def boundary(self):
        self.commit_route()
        if self.gesture_held or getattr(self,'atomic',0):
            return
        for w in self.watches:
            if w.get('force'): raise Flow(w['force'],w['s']['id'])
            if w['latched'] and w['s']['watch_apply']=='action': raise Flow(w['s']['watch_action'],w['s']['id'])

    def press(self,kind,name,down):
        """Send one key or mouse button change and keep track of what is held."""
        token=(kind,name)
        if self.output is not None:
            self.output('raw',kind,name,down)
        else:
            inp=self.input
            if kind=='key':
                inp.key(name,down)
            else:
                inp.mouse_button(getattr(inp.buttons,name),down)
        if down:
            self.press_owner=threading.current_thread()
            if token not in self.pressed:
                self.pressed.append(token)
        elif token in self.pressed:
            self.pressed.remove(token)

    def press_keys(self,keys):
        """A chord's keys down at once (one SendInput, stop checked once, 12-22):
        a stop never leaves a modifier pressed and let go alone."""
        inp=getattr(self,'input',None)
        if len(keys)<2 or self.output is not None or not hasattr(inp,'chord'):
            for key in keys:self.press('key',key,True)
            return
        inp.chord(keys,True)
        self.press_owner=threading.current_thread()
        for key in keys:
            if ('key',key) not in self.pressed:
                self.pressed.append(('key',key))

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
        # 12-22 (T60): only the thread that pressed lets go and presses again.
        # A board's loop thread waits in the same pause: it let go of the
        # input thread's key, and pressed it again on resume even when the
        # input thread had finished with it meanwhile (a key left down).
        if not self.pressed or getattr(self,'press_owner',None) not in (None,threading.current_thread()):
            return None
        position=None
        if self.output is None and any(kind=='button' for kind,_ in self.pressed):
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
        self.emit('log','일시정지 · 누르고 있던 키와 버튼을 뗐어요')
        return held,position

    def resume_inputs(self,state):
        if not state:
            return
        held,position=state
        # T09 S2: the user may have switched windows or moved the scoped
        # window while paused: check again before anything is pressed.
        if any(kind=='key' for kind,_ in held):
            self.guard_focus('resume')
        if position is not None and any(kind=='button' for kind,_ in held):
            self.guard_point('resume',*position)
        if position is not None:
            try:
                self.input.move_to(*position)
            except Exception:
                pass
        # In the order pressed; keys next to each other again as one chord (12-22, T92 P1-6)
        keys=[]
        for kind,name in held+[(None,None)]:
            if kind=='key':
                keys.append(name); continue
            if keys:
                self.press_keys(keys); keys=[]
            if kind is not None:
                self.press(kind,name,True)
        self.emit('log','계속 · 떼었던 키와 버튼을 다시 눌렀어요')

    def wait_for_pointer_target(self,x,y):
        if self.editor_at is None or not self.editor_at(x,y):
            return False
        diagnostics.refuse('editor','editor_cover')
        self.emit('input_blocked',None)
        try:
            while self.editor_at(x,y):
                self.sleep(.05)
            self.check()
            self.boundary()
            return True
        finally:
            self.emit('input_clear',None)

    def gate(self):
        """The input gate among tabs, or among the cards of a watch board
        (card_gate, 12-22): None when this run is alone. With a mouse per
        node (v69) it is the gate of the window this node works in now."""
        gate=self.input_gate or getattr(self,'card_gate',None)
        return self.lane if isinstance(gate,WindowGates) else gate

    def enter_window(self,window):
        """v69 ('수동'): from here on this node waits its turn in this
        window's line only. The old window is let go before the new one is
        waited for: a node never holds two, so two nodes never wait for each
        other. What was found before the wait is confirmed after it."""
        gates=self.input_gate or getattr(self,'card_gate',None)
        if not isinstance(gates,WindowGates) or not window or self.gesture_held:
            return
        lane=gates.of(window)
        if lane is self.lane:
            return
        old,self.lane=self.lane,lane
        if old is not None:
            old.release(self)
        if self.lane_depth:
            if old is not None:
                old.leave(self)
            self.yielded=False
            lane.enter(self.cancel,self.gate_priority(),self)

    def by_window(self):
        """Other nodes work beside this one, each with its own mouse."""
        return self.manual and isinstance(self.input_gate or getattr(self,'card_gate',None),WindowGates)

    def enter_window_of(self,kind,args):
        if self.by_window():
            import node_mouse
            self.enter_window(node_mouse.window_of(self,kind,args))

    def enter_window_at(self,point):
        if point and self.by_window():
            import node_mouse
            self.enter_window(node_mouse.window_at(*point))

    def gate_priority(self):
        """The tab's input priority; on a watch board the card's row breaks
        ties, the upper row first (v68, row_rank below 1)."""
        return self.p.get('input_priority', 5)+getattr(self,'row_rank',0.)

    def input_turn(self):
        self.check(False)
        gate=self.gate()
        if not gate:
            return nullcontext()
        if getattr(self,'yielded',False):
            self.take_back(gate)
        return gate.turn(self.cancel, self.gate_priority(), self)

    def input_bundle(self):
        """One card's actions keep the input turn among tabs (12-22, P0)."""
        if isinstance(self.input_gate or getattr(self,'card_gate',None),WindowGates):
            self.check(False)
            return LaneBundle(self)
        gate=self.gate()
        if not gate:
            return nullcontext()
        self.check(False)
        if getattr(self,'yielded',False):
            # T92 P0-1: inside its own card after giving way: the card's turn
            # again first, so this inner bundle is part of it and its end
            # never lets the card's turn go while the card still runs.
            self.take_back(gate)
        return gate.bundle(self.cancel, self.gate_priority(), self)

    def bundle_boundary(self):
        """Between two rounds of a repeat group: a waiting tab may go."""
        gate=self.gate()
        if gate:
            if getattr(self,'yielded',False):
                self.take_back(gate)
            gate.boundary(self.cancel, self.gate_priority(), self)

    def give_way(self):
        """12-22 (complex 20-node check): while this card waits (a delay, an
        image it waits for), another card or tab may send its inputs. Only
        where the wait ends in an input that finds its own place again
        (yield_ok, set per step by execute): a key, typed text or a scroll
        after the wait keeps the turn, so nothing can take its focus. Never
        inside a gesture or while anything is held."""
        if not self.may_yield or not getattr(self,'yield_ok',False) or getattr(self,'yielded',False):
            return
        gate=self.gate()
        if not gate or self.gesture_held or getattr(self,'atomic',0) or self.pressed or getattr(self,'borrowed',False):
            return              # (with the real mouse in hand it never waits for a window: two nodes would wait for each other)
        if gate.give_way(self):
            self.yielded=True
            self.yield_mark=getattr(gate,'sent',0)

    def take_back(self, gate):
        """Before the next input after give_way: the bundle again. Inputs of
        others meanwhile: the next input must find its own place (disturbed)."""
        gate.reclaim(self.cancel, self.gate_priority(), self)
        self.yielded=False
        if getattr(gate,'sent',0)!=getattr(self,'yield_mark',0):
            self.disturbed=True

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
            diagnostics.refuse(kind,'elevated')
            raise ElevatedWindow(f'관리자 권한 창 · {kind}')

    FIRST_STALE=.2       # s between a card's confirmation and its first input (with other cards)
    POSITIONED=('click','configured_click','drag')

    def guard_disturbed(self,kind,args):
        """12-22: after this card gave way and another one sent input, an
        input that goes wherever the focus or the pointer now is (a key,
        text, a scroll, a held key) is refused until an input of its own has
        found its place again (a click, a drag, a recorded point)."""
        if not getattr(self,'disturbed',False):
            return
        if kind=='event' and args[0].get('type')=='move':
            return            # a move sends nothing to a window; it does not find a place either
        if kind in self.POSITIONED or (kind=='event' and args[0].get('type')=='mouse' and args[0].get('down')
                                       and 'x' in args[0] and 'y' in args[0]):
            self.disturbed=False
            return
        from automation_errors import InputTargetChanged
        diagnostics.refuse(kind,'focus_changed')
        raise InputTargetChanged('다른 작업이 입력한 뒤라 포커스가 바뀌었을 수 있어 입력하지 않음')

    def guard_scope(self,kind,args):
        """P0-01: every point of this input (and, for keys, the foreground
        window) must lie inside the run scope, or the run stops."""
        if self.p.get('run_scope') is None:
            return
        import run_scope
        limit=self.scope_limit()
        pointer=None
        if kind=='scroll' or (kind=='event' and args[0].get('type')=='scroll'):
            inp=getattr(self,'input',None)
            pointer=inp.mouse.position if inp is not None else None
            pointer=tuple(pointer) if pointer else None      # (a node's own mouse may be nowhere yet)
        try:
            run_scope.check_points(limit,run_scope.points_of(kind,args,pointer))
        except OutOfScope:
            diagnostics.refuse(kind,'out_of_scope')
            raise
        if run_scope.is_key(kind,args):
            self.guard_focus(kind)

    def guard_focus(self,kind):
        """The foreground window must lie inside the run scope before a key
        goes out (checked again after a focus change and on resume, T09)."""
        if self.p.get('run_scope') is None or self.output is not None:
            return
        import run_scope
        limit=self.scope_limit()
        if self.manual:
            centre=self.input.window_center()   # its keys go to its own window, not to the front one
            if centre is None:
                return                           # nothing to type into: refused by the send itself
        else:
            centre=run_scope.foreground_center()
        if centre is None or not run_scope.inside(limit,*centre):
            diagnostics.refuse(kind,'out_of_scope')
            raise OutOfScope('앞에 있는 창이 움직일 곳 밖이라 키 입력을 멈춤')

    def guard_point(self,kind,x,y):
        """One pointer position inside the run scope (checked again just
        before a press after a wait, T09 S6)."""
        if self.p.get('run_scope') is None:
            return
        import run_scope
        try:
            run_scope.check_points(self.scope_limit(),[(x,y)])
        except OutOfScope:
            diagnostics.refuse(kind,'out_of_scope')
            raise

    def send(self,kind,*args,revalidate=None,retry_pointer=None):
        self.enter_window_of(kind,args)
        with self.input_turn():
            self.send_input(kind,*args,revalidate=revalidate,retry_pointer=retry_pointer)

    def guard_first(self,uid,still):
        """Until the first input of this card: still() must confirm it once
        more if the run was paused or another tab sent input meanwhile (a card
        with only keys would type them for an image that left)."""
        # 12-22: its own count of inputs, not the run's (epoch): on a board
        # the cards' inputs all count in the epoch, and another card's input
        # made this one look 'already sent', skipping its check.
        self.first_input=(getattr(self,'sent_inputs',0),self.paused_time,uid,still,getattr(self.gate(),'sent',0),
                          time.monotonic() if self.gate() else None)

    def check_first(self):
        first=self.first_input
        if first is None:
            return
        self.check()               # (waits here while paused)
        sent,paused,uid,still,others=first[:5]
        at=first[5] if len(first)>5 else None
        # 12-22 (complex 20-node, real input): a card that waited for its
        # turn longer than FIRST_STALE checks again too; its image may have
        # left by itself while another card held the turn without sending.
        if getattr(self,'sent_inputs',0)==sent and (self.paused_time-paused>.04 or others not in (None,getattr(self.gate(),'sent',0))
                                                    or (at is not None and time.monotonic()-at>self.FIRST_STALE)):
            try:
                ok=still()
            except CaptureError:
                ok=False
            if not ok:
                diagnostics.refuse(uid,'left_while_paused')
                raise LeftBeforeInput(uid)
        self.first_input=None

    def time_given(self):
        """The card itself waits (a delay step): by then its image may be gone
        as intended, so its first input is no longer checked again."""
        self.first_input=None

    def send_input(self,kind,*args,revalidate=None,retry_pointer=None):
        if kind=='drag' and self.manual and self.output is None:
            from input_gate import RealMouse
            with RealMouse(self):        # may wait for the user's hand: all checks come after it
                return self.send_input(kind,*args,revalidate=revalidate,retry_pointer=retry_pointer)
        self.front_first(kind,args)     # first: the checks below see what changed while it waited (T118)
        self.check_first()
        try:
            self._send_input(kind,*args,revalidate=revalidate,retry_pointer=retry_pointer)
        finally:
            # Whatever was found before this input may no longer be there.
            self.epoch+=1
            self.input_at=time.monotonic()     # see settle_after_input
            gate=self.gate()
            if gate:
                gate.sent=getattr(gate,'sent',0)+1

    def turn_wheel(self,inp,dx,dy):
        """Notch by notch (win_input.notches), so stop and pause take effect
        in the middle. All of it is for the place it began at (T120: the rest
        after a pause went wherever the user had left the pointer)."""
        steps=[(0,n) for n in notches(dy)]+[(n,0) for n in notches(dx)]
        x,y=inp.mouse.position
        for index,step in enumerate(steps):
            if index:
                time.sleep(NOTCH_GAP)
                paused=self.paused_time
                self.check(False)
                if self.paused_time!=paused:
                    self.wait_for_pointer_target(x,y)
                    self.guard_elevated('click',(x,y))
                self.guard_point('scroll',x,y)
                a,b=inp.mouse.position
                if max(abs(a-x),abs(b-y))>2:
                    inp.mouse.position=(x,y)
            inp.mouse.scroll(*step)

    def front_first(self,kind,args):
        """12-24: a key waits until the window this run clicked just now is in
        front (front_window)."""
        import run_scope
        if self.output is not None or self.manual or not run_scope.is_key(kind,args):
            return
        hwnd,at=self.__dict__.pop('front_due',None) or (None,0.)
        front_window.wait(hwnd if time.monotonic()-at<front_window.WAIT else None,self.check)
        if kind!='event' or args[0].get('down') and not args[0].get('target'):
            self.not_own_window(kind)

    def not_own_window(self,kind):
        """12-27: never a key into the program itself: to the window that was in front before it, or none at all."""
        if self.output is None and not self.manual and not front_window.hand_back():
            from automation_errors import NoWindowForKeys
            diagnostics.refuse(kind,'focus_changed')
            raise NoWindowForKeys(kind)

    def note_front(self,kind,args):
        """The window this click is for, read just before it."""
        import run_scope
        if kind=='event' and not (args[0].get('type')=='mouse' and args[0].get('down')) or run_scope.is_key(kind,args):
            return
        points=run_scope.points_of(kind,args,None)
        self.front_due=(front_window.clicked(*points[0]),time.monotonic()) if points else None

    confirmed=None        # 12-27: paused_time when the place of a click was last confirmed (confirm_target)
    def after_pause(self,args,revalidate):
        """A click whose place was confirmed before a pause (or before the user's hand went first) is confirmed again:
        the screen went on meanwhile, and it was sent to the old place."""
        while revalidate is not None and self.confirmed not in (None,self.paused_time):
            self.confirmed=self.paused_time
            args=(*revalidate(),*args[2:])
        return args

    def _send_input(self,kind,*args,revalidate=None,retry_pointer=None):
        self.check()
        self.boundary()
        if kind in ('click','configured_click'):
            args=self.after_pause(args,revalidate)
        self.route_frame=None
        if kind=='configured_click' and self.input_gate and revalidate is not None:
            args=(*revalidate(),*args[2:])
        if self.output is None and not self.manual:
            self.note_front(kind,args)
        self.guard_scope(kind,args)
        self.guard_disturbed(kind,args)
        if self.manual and self.output is None:
            import node_mouse
            return node_mouse.send_direct(self,kind,args,revalidate)
        self.sent_inputs=getattr(self,'sent_inputs',0)+1   # P1-07: a step that sent anything is never retried
        if self.output is not None: self.output(kind,*args); return
        self.guard_elevated(kind,args)
        from desktop import Input
        if not hasattr(self,'input'):self.input=Input()
        if hasattr(self.input,'stop'):self.input.stop=self.cancel
        inp=self.input
        if kind=='click':
            if self.wait_for_pointer_target(*args[:2]):
                self.guard_point(kind,*args[:2])
            inp.click_at(*args[:2],inp.buttons.left);return
        if kind in ('configured_click','drag','key','hold'):
            self.atomic=getattr(self,'atomic',0)+1
            try:
                return self._send_whole(inp,kind,*args,revalidate=revalidate,retry_pointer=retry_pointer)
            finally:
                self.atomic-=1
        return self._send_part(inp,kind,*args)

    def _send_whole(self,inp,kind,*args,revalidate=None,retry_pointer=None):
        """Inputs that are one gesture: pause and stop act at once, a jump or a
        repeat-watch break waits for the gesture's end."""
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
                    x,y=self.after_pause((x,y),revalidate)
                    self.guard_scope('click',(x,y))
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
                if i+1<clicks:self.sleep(self.paced(interval))
            return
        if kind=='drag':
            x,y,x2,y2,duration=args
            duration=self.paced(duration)
            self.wait_for_pointer_target(x,y)
            self.guard_point(kind,x,y)
            inp.move_to(x,y)          # there, or no press: Windows keeps the pointer on the screens there are (T131)
            self.press('button','left',True)
            try:
                for i in range(1,61):
                    self.sleep(duration/60)
                    point=(round(x+(x2-x)*i/60),round(y+(y2-y)*i/60))
                    if i%10==0 or i==60: self.guard_point(kind,*point)   # the scoped window may move (T09 S6)
                    inp.mouse.position=point
                inp.place=point           # let go there, wherever the user moves the mouse just then
            finally:self.release_pressed([('button','left')])
            return
        if kind in ('key','hold'):
            keys=args[0].split('+')
            try:
                self.press_keys(keys)
                self.sleep(args[1] if kind=='hold' else .05)       # as the settings say, and as keys in a row (12-26: 0.01 s)
            finally:
                self.release_pressed([('key',key) for key in reversed(keys)])
            return

    def follow(self,inp,point):
        """The next place of a recorded path. With a button held the path is a drag: the user moving the mouse in just
        that moment had it let go halfway (2 of 659 drags in an hour, 12-27), so the pointer is put there again. A
        press is not tried again here: nothing is held, and nothing is let go in a wrong place."""
        for left in range(39,-1,-1):
            try:
                return inp.move_to(*point)
            except PointerMoved:
                if not left or not any(kind=='mouse' for kind,_ in self.gesture_held):
                    raise
            self.sleep(.005)

    def _send_part(self,inp,kind,*args):
        if kind=='text':
            # One character at a time, so stop and pause take effect mid-text.
            for character in args[0]:
                self.check(False)
                self.not_own_window(kind)       # (paused and gone on with the program's own buttons)
                self.guard_focus(kind)          # T09 S2: after a pause the foreground may differ
                (inp.type if hasattr(inp,'type') else inp.keys.type)(character)
            return
        if kind=='scroll':
            self.wait_for_pointer_target(*inp.mouse.position)
            self.guard_point(kind,*inp.mouse.position)
            self.turn_wheel(inp,0,args[0]);return
        if kind=='event':
            e=args[0]
            guard=self.wait_for_pointer_target if e['type']=='scroll' or e.get('down',False) else None
            if 'x' in e and 'y' in e:
                if e.get('anchor'):
                    from screen_ui import resolve
                    point=resolve(e['anchor'],e['type']=='scroll' or e.get('down',False),
                                  activate=e['type']=='mouse' and e.get('down',False),
                                  wait_if_covered=guard)
                    self.guard_scope('click',point)
                else:
                    point=(e['x'],e['y'])
                    if guard and guard(*point):
                        self.guard_point('event',*point)
                self.follow(inp,point)
            elif e['type']=='scroll':
                self.wait_for_pointer_target(*inp.mouse.position)
            if e['type']=='mouse':
                self.press('button',e['button'],e['down'])
            elif e['type']=='scroll':self.turn_wheel(inp,e.get('dx',0),e['dy'])
            elif e['type']=='key':
                if e.get('target') and (e['down'] or ('key',e['key']) not in self.gesture_held):
                    from screen_ui import focus_window
                    focus_window(e['target'])
                    self.guard_focus('event')    # T09 S1: the focused window may lie outside the scope
                if 'korean_mode' in e:
                    from keyboard_ime import restore_korean_mode
                    mode=e['korean_mode']
                    if not restore_korean_mode(mode) and mode:
                        raise RuntimeError('대상 창에서 한글 입력 모드를 사용할 수 없어요.')
                self.press('key',f'vk:{e["vk"]}' if 'vk' in e else e['key'],e['down'])
            return
    def replay_events(self,events,step_id=None,speed=1.):
        # speed: a path card played faster (2.0 = twice as fast) or slower;
        # the points and their order are the same.
        turn=ExitStack()
        if self.manual and self.output is None:
            import node_mouse
            if node_mouse.needs_real(events):
                from input_gate import RealMouse
                self.enter_window_of('event',(next(e for e in events if 'x' in e or e.get('anchor')),))
                with RealMouse(self):
                    return self.replay_events(events,step_id,speed)
            node_mouse.check_path(events)      # played whole or not at all
        before=None
        try:
            for e in events:
                # card speed x run speed (P1-03); never how long a key is held (2 s at 1.5x was 1.33 s, 12-26), alone or with
                # others or while the mouse moves, nor a button pressed and let go at one place (T131)
                held=any(kind=='key' for kind,_ in self.gesture_held) or (
                    e['type']=='mouse' and not e['down'] and before is not None and before['type']=='mouse' and before['down'])
                before=e
                self.sleep(e['delay']/(speed if held else speed*self.speed))
                wait_started=None
                while True:
                    try:
                        if self.input_gate:
                            if not self.gesture_held:
                                self.enter_window_of('event',(e,))
                                turn.enter_context(self.input_turn())
                            self.send_input('event',e)
                        else:
                            self.send('event',e)
                        if wait_started is not None:
                            self.emit('active',step_id)
                            self.emit('log','대상 창이 다시 사용 가능해져 녹화 동작을 계속해요.')
                        break
                    except TargetUnavailable as error:
                        repeating = self.continuous or self.visible_repeat_depth or self.repeat is not None
                        if not repeating or step_id is None:
                            raise
                        if self.gesture_held:
                            self.emit('log',f'대상 창이 가려져 진행 중이던 녹화 동작을 중단했어요. · {public_message(error)}')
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
                    self.pressed.clear()       # let go: a pause later pressed it again, and it stayed down (T131)
            finally:
                self.gesture_held.clear()
                turn.close()
