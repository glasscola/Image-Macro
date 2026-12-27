"""Runner part (K01): Waiting for images: polling, disappearance, image routes and their actions.

These methods are written here but run with core's module namespace (see
core._adopt), so they see core's names exactly as before, including names
that tests or the app replace on core at run time.
"""


class WaitMixin:
    LOOKS=(.15,.15)         # s between the looks that say a picture has left its place

    @staticmethod
    def near_box(found,before):
        a,b=found.get('box'),(before or {}).get('box')
        return bool(a and b) and max(abs(p-q) for p,q in zip(a[:2],b[:2]))<=8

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

    def reader_ahead(self,capture):
        """The run's thread that reads on while a large picture is waited for (read_ahead)."""
        if capture is None:
            return None
        if self.screen_reader is None:
            from read_ahead import ReadAhead
            self.screen_reader=ReadAhead(lambda:self.epoch,capture)
        return self.screen_reader

    def start_image_recovery(self,step,stop,result,frame=None,heavy=True):
        def checkpoint():
            if stop.is_set() or self.cancel.is_set() or self.paused.is_set():
                raise Halt()
        epoch=self.epoch
        mine=False
        began=time.monotonic()
        try:
            asked=time.monotonic()
            while not mine:
                checkpoint()
                mine=PRECISE.acquire(timeout=.05)
            if time.monotonic()-asked>PRECISE_STALE:
                frame,epoch=None,self.epoch        # waited: it looks at the screen as it is now
            candidate=self.probe(step,shared_frame=frame,diagnostic=False,checkpoint=checkpoint,budget=2,
                                 heavy=heavy)
            if candidate['found'] and not stop.is_set():
                result.append(dict(candidate,_epoch=epoch))
        except (Halt,CaptureError):
            pass
        except Exception as error:
            result.append(error)
        finally:
            if mine:
                PRECISE.release()
            ended=time.monotonic()
            self.recovery_rest=ended+min(RECOVERY_REST,ended-began)

    def settle_after_input(self):
        """Before a decision on the screen: its own last input is given
        INPUT_SETTLE s to show. No wait when nothing was sent just now."""
        at=getattr(self,'input_at',None)
        left=0 if at is None else INPUT_SETTLE-(time.monotonic()-at)
        if left>0:
            self.sleep(left)

    def poll_image(self,s,recovery_stop=None,runtime_capture=None):
        if self.carried and self.carried[0]==s['id']:
            _,result=self.carried
            self.carried=None
            return result
        retry_missing=repeat_waits_for_image(s,self.continuous)
        once=s['kind'] not in ('image','wait') or (s['image_mode']=='once' and not retry_missing)
        if once:
            self.settle_after_input()
        # 12-24: on a busy screen the light look settles nothing (160 ms of
        # 460): a step that needed the thorough one starts with it from then on.
        budget=PROOF_BUDGET if once and s['id'] in self.proof_first else 1
        checks=0
        elapsed=0.
        hits=0
        old=None
        previous=None
        recovered=[]
        import recognition_large
        large=s['image'] in self.templates and recognition_large.of(self.templates[s['image']]) is not None
        # A large picture is seen by the quick look itself; the precise search
        # (blurred, turned, partly covered) then only takes the cores from it.
        next_recovery=time.monotonic()+(LARGE_RECOVERY if large else .16 if not scoped(s) else .32)
        # One look at a large picture takes long enough for another to come and
        # go: the screen is read on meanwhile. Not for a step with a time limit:
        # 'not there' is said of a screen read at that moment.
        ahead=self.reader_ahead(runtime_capture) if large and recovery_stop is not None and (
            retry_missing or s.get('wait_forever')) else None
        recovery_frame=None
        light_frame=None
        outage_started=None
        from stillness import Stillness
        stillness=Stillness()
        still_checked=0.
        full_at=0.
        last_empty=None
        step_at=time.monotonic()
        undecided=None             # (v69) since when a one-look step could not tell
        self.still_since.pop(s['id'],None)
        while True:
            started=time.monotonic()
            before=elapsed             # when this look began, in the step's own time
            glanced=False
            paused=self.paused_time
            self.check()
            if self.paused_time!=paused:
                recovery_frame=None
                if ahead is not None:
                    ahead.forget()
            self.boundary()
            quick=False
            try:
                point=self.confirm_target(s,previous) if self.native_capture and hits and previous else None
                if point is None:
                    quick=recovery_stop is not None
                    candidate=recovered.pop() if recovered else None
                    if isinstance(candidate,Exception):
                        raise candidate
                    if candidate is not None and candidate.pop('_epoch',self.epoch)!=self.epoch:
                        # Found on a screen from before the last input.
                        diagnostics.refuse(s['id'],'epoch')
                        candidate=None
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
                                r=self.probe(s,budget=budget,quick=quick,
                                             runtime_capture=runtime_capture if ahead is None or self.saving(s['id']) else ahead)
                            else:
                                r=self.probe(s,budget=budget,quick=quick)
                            full_at=time.monotonic()
                            last_empty=None if r['found'] else dict(r)
                    if quick and recovery_stop and not glanced and not r['found'] and checks>=2 and started>=next_recovery and (
                            not large or started>=self.recovery_rest) and (
                            self.recovery_thread is None or self.recovery_thread.done()):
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
                            # Only a whole-desktop read is shared. Under a run scope
                            # (P0-01) last_frame is the scope's crop, near an anchor
                            # the crop around it: shared as the desktop it failed the
                            # layout check, and the precise search never ran (12-22,
                            # transparent star on a busy background never found). It
                            # reads its own area then.
                            shared = frame if getattr(self,'last_whole',False) else None
                            try:
                                if self.recovery_pool is None:
                                    from concurrent.futures import ThreadPoolExecutor
                                    self.recovery_pool=ThreadPoolExecutor(1,thread_name_prefix='ImageMacro precise search')
                                self.recovery_thread=self.recovery_pool.submit(
                                    self.start_image_recovery,s,recovery_stop,recovered,shared,due)
                            except (OSError,RuntimeError) as error:
                                self.emit('log',f'백그라운드 검색 시작 실패 · 일반 검색으로 계속 · {report("백그라운드 검색",error)}')
                                recovery_stop=None
                        next_recovery=time.monotonic()+(SAVER_RECOVERY if self.saving(s['id']) else LARGE_RECOVERY if large else .18)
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
            if once and status=='incomplete' and not quick and budget<PROOF_BUDGET:
                # A one-look check had one candidate budget: on a screen with
                # several like pictures, or a busy desktop, it stopped undecided
                # (12-22 tree check). It looks once more, checking every
                # candidate (PROOF_BUDGET).
                budget=PROOF_BUDGET
                self.proof_first.add(s['id'])
                continue
            if once and s['kind']=='condition':
                # v69 diagnosis: what a condition decided, on which read, when.
                self.emit('log',f'{s["name"]} · 조건 판정 · {status or ("found" if r.get("found") else "")} '
                                f'{r.get("code") or ""} · 점수 {float(r.get("score") or 0):.3f} 크기 {float(r.get("scale") or 1):.2f} '
                                f'상자 {tuple(r["box"]) if r.get("box") else None} · 단계 시작 뒤 검색 {1000*(started-step_at):.0f}ms '
                                f'~ {1000*(time.monotonic()-step_at):.0f}ms · 후보 한도 {budget}')
            if once and status in ('ambiguous','insufficient','incomplete'):
                own=time.monotonic()-self.paused_time
                undecided=own if undecided is None else undecided
                if own-undecided<UNDECIDED_LOOK:
                    # v69: nothing is decided by it, so nothing is lost by
                    # another look; the time limit keeps a real doubt a stop.
                    self.report_wait(s['id'],0,status,r.get('reason',''))
                    self.sleep(UNDECIDED_EVERY)
                    continue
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
                if before<s['timeout'] and not (quick and status=='incomplete'):
                    # The last look began before the limit and took longer
                    # than what was left: 'not there' is said only of a
                    # screen read at the limit or after it.
                    continue
                if quick and status=='incomplete':
                    # While the precise search runs aside, every poll is a quick
                    # one ("quick search done, checking the new screen") and the
                    # aside search reports only finds: a picture that is not
                    # there was never proven absent, so its "if not found" branch
                    # never ran (since v16; 12-22 tree check). The current screen
                    # is searched completely once: found, absent, or still
                    # undecided (then stopped as before).
                    # (stop and pause act inside it: the search's own check)
                    try:
                        if runtime_capture is not None:
                            r=self.probe(s,budget=PROOF_BUDGET,runtime_capture=runtime_capture)
                        else:
                            r=self.probe(s,budget=PROOF_BUDGET)
                        status=r.get('status')
                    except CaptureError:
                        pass                       # undecided, as before
                    if r['found'] and s['stable']>1:
                        # Seen once, at the limit: not the steady sight the step
                        # asks for (T66). Neither found nor absent.
                        r,status=dict(r,found=False),'incomplete'
                    if r['found']:
                        with self.route_lock:
                            self.seen_images.add(s['id'])
                        self.learn(s,r)
                        return r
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
                    self.report_wait(action['id'],0,'capture_error','클릭 위치를 읽을 수 있을 때까지 기다려요.')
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
            self.report_wait(action['id'],0,'moved','클릭 위치를 새 화면에서 확인해요.')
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

    def left_at_click(self,source):
        """What a picture gone at its click ends: the node it starts, quietly; any other step was not done (T131)."""
        if source['id']==getattr(self,'own_step',None):
            return ImageLeft(source['id'])
        return LeftAtClick(source['id']) if source['kind']=='image' else RuntimeError('클릭 직전 이미지가 사라졌어요.')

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
                self.sleep(self.paced(action['interval']))
            while True:
                try:
                    self.send('configured_click',*result['point'],action['button'],1,0,
                              revalidate=confirm)
                    break
                except (InputTargetChanged,PointerMoved):
                    if index:
                        self.emit('log','대상이 바뀌어 남은 클릭을 취소했어요.')
                        return
                    if not (retry or source.get('repeat_while_visible')):
                        self.emit('log','입력 차례에 이미지가 사라져 클릭하지 않았어요.')
                        raise self.left_at_click(source)
                    _,result=self.locate_click(source,result,action,retry)
        self.emit('log',f'{source["name"]} · 클릭 입력 전달')

    def presence(self, image, previous=None, *, budget=1, left=None):
        """left: a list; gets True when it was away from its place in three looks over .3 s
        before the whole search began, which can take longer than it is gone."""
        if previous and previous.get('box') and not image.get('repeat_while_visible'):
            point=self.confirm_target(image,previous)
            for wait in self.LOOKS if left is not None and point is None else ():
                self.sleep(wait)
                point=self.confirm_target(image,previous)
                if point is not None:
                    break
            else:
                if left is not None and point is None:
                    left.append(True)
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
        # 12-27: gone for 1.2 s, and one look over the whole screen took 1.6 s: it was back at the second, and never clicked again.
        quick=self.native_capture and local and not following and not absence_grace
        was_gone=False
        while True:
            self.sleep(delay)
            delay=.025
            left=[] if quick and not was_gone else None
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
                current=self.presence(image,result if local else None,budget=budget,**(dict(left=left) if left is not None else {}))
            except CaptureError:
                current=dict(found=False,status='capture_error',reason='화면을 읽을 수 없어요')
            if current['found']:
                if was_gone and self.near_box(current,result):       # away from its place, nowhere else, and back in it
                    break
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
                was_gone=was_gone or bool(left)
                if misses>=2 and now-missing_since>=absence_grace:
                    if absence_grace and budget<2:
                        budget=2
                        delay=0
                        continue
                    break
                budget=1
                self.report_wait(image['id'],int(now-missing_since),'disappearing',
                                 '대상이 다시 보이는지 확인해요')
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
                    if error.image_id!=uid or isinstance(error,LeftAtClick):
                        raise
                    return isinstance(error,LeftBeforeInput)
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
