"""Runner part (K01): Searching: the step's image on a screen read, its looks, landmarks, learned
shapes and the click-time confirmation.

These methods are written here but run with core's module namespace (see
core._adopt), so they see core's names exactly as before, including names
that tests or the app replace on core at run time.
"""


class SearchMixin:
    def capture(self,roi):
        try:
            return self.capture_source(roi)
        except Exception as error:
            raise CaptureError(str(error)) from error

    def prepare_large(self):
        """Beside the run: what the first look at each large picture needs, so
        a picture shown for a moment is not missed while it is prepared."""
        import recognition_large
        from recognition import warm_large
        done,sizes=set(),None
        for s in walk(self.p['steps']):
            for image in (s.get('image'),*s.get('alternates',[])):
                model=self.templates.get(image)
                if model is None or image in done or not s['enabled'] or recognition_large.of(model) is None:
                    continue
                done.add(image)
                if sizes is None:
                    try:
                        from desktop import monitors
                        sizes={m.get('dpi',96) for m in monitors()}
                    except Exception:
                        sizes={96}
                for dpi in sizes:
                    if self.cancel.is_set():
                        return
                    try:
                        warm_large(model,s['scales'],self.p['images'][image].get('dpi'),dpi,s['threshold'],
                                   color=s.get('color_match',True))
                    except Exception:
                        pass        # made again, and reported, by the search itself

    def probe(self,s,image=None,**options):
        # v68: how many image searches run at once in the whole program (now, most).
        with SEARCHES['lock']:
            SEARCHES['now']+=1
            SEARCHES['most']=max(SEARCHES['most'],SEARCHES['now'])
        try:
            if not diagnostics.ENABLED:
                return self.same_size(s,image,self._probe(s,image,**options))
            started=time.perf_counter()
            r=self.same_size(s,image,self._probe(s,image,**options))
            diagnostics.search(s['id'] if image is None else f"{s['id'][:4]}{image[:4]}",
                               (time.perf_counter()-started)*1000,r)
            return r
        finally:
            with SEARCHES['lock']:
                SEARCHES['now']-=1

    def size_place(self,s,box):
        """The name a search gives the region a box is in (its 'monitor'):
        '지정 영역' when the step searches an area, else the monitor. 12-23
        (P0-04): the board's detector gives none, and a size it learned was
        kept under another key than the searches look it up by (N01)."""
        if self.area(s):
            return '지정 영역'
        if not self.native_capture or not box:
            return None
        from desktop import monitors
        cx,cy=box[0]+box[2]/2,box[1]+box[3]/2
        for m in monitors():
            x,y,w,h=m['rect']
            if x<=cx<x+w and y<=cy<y+h:
                return m.get('device')
        return None
    def same_size(self,s,image,r):
        """v68 (P0, look-alikes): on one screen a picture keeps its size during
        a run. Once found for sure (score SIZE_PROOF or more) its size there is
        known; a weaker match at a size SIZE_DRIFT away is another thing that
        looks like it (a red timer for a red error mark at 126%, '0K' for 'OK'
        at 86%: 0.94 both), not clicked. Pictures shown at another size for
        real were measured at 0.90-0.95 too, so no threshold could tell them
        apart (docs/v68-20261222.md); a sure match at the new size teaches it."""
        key=(image or s.get('image'),r.get('monitor'))
        size=r.get('scale')
        if not key[0] or not r.get('found') or not size:
            return r
        sizes=self.__dict__.setdefault('image_sizes',{})
        known=sizes.get(key)
        score=float(r.get('score') or 0)
        if known and abs(size/known-1)>SIZE_DRIFT and score<SIZE_PROOF:
            self.emit('log',f'{s["name"]} · 크기가 다른 닮은꼴이라 누르지 않음 ({size:.0%}, 이 화면에서는 {known:.0%})')
            return dict(r,found=False,status='not_found',reason='크기가 다른 닮은꼴',code='rival',
                        refused_boxes=list(r.get('refused_boxes') or ())+([tuple(r['box'])] if r.get('box') else []))
        if score>=SIZE_PROOF:
            sizes[key]=size
        return r

    def absent_proven(self,s,r):
        """v69 (fix 2): whether a condition's 'not found' proves the picture
        is not there. A refused look-alike ('rival') or an unfinished search
        does not; a look-alike far from the card's work place ('far', set by
        watch_board.CardRun) is covered and that same screen read searched
        to the end."""
        from gate import code_of
        if r.get('found'):
            return False
        code=code_of(r)
        if code not in UNPROVEN_CODES:
            return True
        if 'masked' in r:
            return r['masked']=='absent'
        if code!='rival' or not r.get('far'):
            return False
        return self.recheck_masked(s,r)[0]=='absent'

    def settle_rival(self,s,r):
        """v69 (fix 2, second attempt): a condition whose best candidate was
        a far look-alike looks again on the same read with it covered. Found
        then (and accepted by the size and place rules): the condition holds
        (a50 245 s: N04's real warning under N15's timer read first)."""
        from gate import code_of
        if r.get('found') or code_of(r)!='rival':
            return r
        if not r.get('far'):
            return self.known_size_look(s,r)
        outcome,m=self.recheck_masked(s,r)
        if outcome=='found':
            return m
        return dict(r,masked=outcome)

    def check_place(self,s,image,r):
        """The board's card checks a find against its work places (watch_board)."""
        return r

    def near_own(self,box):
        """Whether a box is in this card's work place (watch_board.CardRun); a plain run has none."""
        return False

    def known_size_look(self,s,r):
        """v69 fix B (N03 at 114.41 s): a look-alike refused for its size near
        this card's work place may be the picture itself read at a wrong size
        (the lamp at 100 %, score 1.000, read at 120 %, 0.900). That place is
        looked at once more on the same screen read, at the size remembered
        for the picture; only a sure match there (SIZE_PROOF, at that size)
        counts. Anything else stays refused: a real other size or another
        picture is never accepted this way."""
        frame,origin=getattr(self,'last_frame',None),getattr(self,'last_origin',None)
        boxes=[tuple(b) for b in (r.get('refused_boxes') or ([r['box']] if r.get('box') else []))]
        boxes=[b for b in boxes if self.near_own(b)]
        if frame is None or origin is None or not boxes:
            return r
        known=self.__dict__.get('image_sizes',{}).get((s.get('image'),r.get('monitor'))) or 1.
        ox,oy=origin
        for x,y,w,h in boxes:
            side=max(w,h)
            left,top=max(ox,x-side),max(oy,y-side)
            right,bottom=min(ox+frame.width,x+w+side),min(oy+frame.height,y+h+side)
            if right<=left or bottom<=top:
                continue
            crop=frame.crop((left-ox,top-oy,right-ox,bottom-oy))
            # T105 B1: only the remembered size, not a preferred one (the
            # refused 120 % read itself may be remembered as preferred).
            self.no_prefer=True
            try:
                m=self.probe_one(dict(s,scales=[known]),None,exact_frame=(crop,[left,top,right-left,bottom-top]),
                                 diagnostic=False,budget=PROOF_BUDGET)
            except CaptureError:
                return r
            finally:
                self.no_prefer=False
            size=m.get('scale') or 1.
            mb=m.get('box')
            at_place=bool(mb) and x<=mb[0]+mb[2]/2<x+w and y<=mb[1]+mb[3]/2<y+h
            # T105 B2: at the refused place itself, not elsewhere in the crop.
            if (m.get('found') and at_place and float(m.get('score') or 0)>=SIZE_PROOF
                    and abs(size/known-1)<=SIZE_DRIFT):
                m=self.check_place(s,None,self.same_size(s,None,dict(m,monitor=r.get('monitor',m.get('monitor')))))
                if m.get('found'):
                    self.emit('log',f'{s["name"]} · 기억한 크기로 다시 보니 같은 그림 · 점수 {float(m["score"]):.3f} '
                                    f'크기 {size:.2f} 상자 {tuple(m["box"])}')
                    return dict(m,known_look=True)
        self.emit('log',f'{s["name"]} · 기억한 크기({known:.0%})로 다시 봐도 확실하지 않아 보류')
        return r

    def recheck_masked(self,s,r):
        """('absent' | 'found' | None, result) on the last read with the refused boxes covered."""
        frame,origin=getattr(self,'last_frame',None),getattr(self,'last_origin',None)
        boxes=[tuple(b) for b in (r.get('refused_boxes') or ([r['box']] if r.get('box') else []))]
        if frame is None or origin is None or not boxes:
            return None,r
        from PIL import ImageDraw
        from gate import code_of
        image=frame.copy();ox,oy=origin
        image.info.update(getattr(frame,'info',{}))     # a board scope read keeps its scope_rect
        draw=ImageDraw.Draw(image)
        for x,y,w,h in boxes:
            left,top=x-ox-2,y-oy-2
            fill=image.getpixel((min(max(0,left),image.width-1),min(max(0,top),image.height-1)))
            draw.rectangle((left,top,x-ox+w+2,y-oy+h+2),fill=fill)
        try:
            if self.area(s) is None:
                # T104 #1: the same read as the search had (every monitor with
                # its own scale, or the board's scope), not one region.
                m=self.probe_one(s,None,shared_frame=image,diagnostic=False,budget=PROOF_BUDGET)
            else:
                m=self.probe_one(s,None,exact_frame=(image,[ox,oy,image.width,image.height]),
                                 diagnostic=False,budget=PROOF_BUDGET)
        except CaptureError:
            return None,r
        if m.get('found'):
            m=self.check_place(s,None,self.same_size(s,None,m))
        outcome='found' if m.get('found') else 'absent' if code_of(m) not in UNPROVEN_CODES else None
        self.emit('log',f'{s["name"]} · 먼 닮은꼴을 가리고 다시 검사 · '
                        f'{ {"found":"다른 곳에서 찾음","absent":"없음 확인",None:"확인 못 함"}[outcome]}')
        return outcome,m

    def _probe(self,s,image=None,*,shared_frame=None,diagnostic=True,budget=1,quick=False,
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
            from gate import refused_places, text_held
            if text_held(alt) and r.get('status')=='not_found':
                r=dict(alt,image=other)     # held for this look: the target is not proved absent
            places=refused_places(alt)
            if places:
                r=dict(r,refused_boxes=refused_places(r)+places)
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
            # The control's rectangle must also look like the registered
            # image: the same pixel check the click confirmation uses.
            if not self.region_agrees(s,template,box):
                diagnostics.refuse(s['id'],'uia_gate')
                return None
        except (CaptureError,WindowMissing):
            return None
        px=x+min(w-1,round(w*s['offset'][0])); py=y+min(h-1,round(h*s['offset'][1]))
        r=dict(found=True,status='found',reason='발견',score=1.,scale=w/template.width,second=0,
               box=box,point=(px,py),method='uia')
        if diagnostic:
            self.last_detection=r
        return r

    def region_agrees(self,s,template,box,margin=4):
        """Does the screen at box (desktop coordinates) pass the recheck gate
        (score, color, glyph, text) for this template at the box's size?"""
        from desktop import bounds
        x,y,w,h=box
        bx,by,bw,bh=self.area(s) or bounds()
        left,top=max(bx,x-margin),max(by,y-margin)
        right,bottom=min(bx+bw,x+w+margin),min(by+bh,y+h+margin)
        if right-left<w or bottom-top<h:
            return False
        frame=self.capture((left,top,right-left,bottom-top))
        if frame.size!=(right-left,bottom-top):
            return False
        local=dict(box=(x-left,y-top,w,h),scale=w/template.width,point=(x-left,y-top),score=1.)
        result=recheck(frame,template,local,s['threshold'],s['offset'],lambda:self.check(False),
                       color=s.get('color_match',True))
        return bool(result['found'])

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
        own=self.area(s)
        if own and own[0]<=r['point'][0]<own[0]+own[2] and own[1]<=r['point'][1]<own[1]+own[3]:
            return r            # it appeared on its own monitor since the look there
        self.scope_override.add(s['id'])
        self.emit('log',f'{s["name"]} · 다른 모니터에서 찾음 · 이번 실행은 전체 화면에서 찾아요')
        return r

    def learn(self,s,r):
        """Remember how the target actually looks on this screen when it was
        found by a slower, tolerant path (another size, the label's text...).
        Later searches in this run compare those pixels exactly first.
        Kept in memory; the editor adds them to the step as other looks only
        when the project's '찾은 모양 저장' option is on."""
        method=r.get('method')
        if not self.native_capture or s.get('anchor') or not r.get('box') or r.get('large'):
            return
        if method in ('exact_rgb','button','learned','uia','masked','matte','strict') or (method is None and abs(r.get('scale',1)-1)<.03):
            return
        try:
            model=self.templates[r.get('image') or s['image']]
            x,y,w,h=_full_box(r,model) if method=='silhouette' else r['box']
            if w<6 or h<6 or w>4000 or h>4000:
                return
            # Remember only what still passes the same gate as a click: the
            # screen may have changed since the search found it.
            margin=4
            from desktop import bounds
            bx,by,bw,bh=self.area(s) or bounds()
            left,top=max(bx,x-margin),max(by,y-margin)
            right,bottom=min(bx+bw,x+w+margin),min(by+bh,y+h+margin)
            if left>x or top>y or right<x+w or bottom<y+h:
                return
            around=self.capture((left,top,right-left,bottom-top))
            if around.size!=(right-left,bottom-top):
                return
            ox,oy=r['box'][:2]
            local=dict(r,box=(ox-left,oy-top,*r['box'][2:]),
                       point=(r['point'][0]-left,r['point'][1]-top))
            if not recheck(around,model,local,s['threshold'],s['offset'],
                           color=s.get('color_match',True))['found']:
                diagnostics.count('learn_rejected')
                return
            image=around.crop((x-left,y-top,x-left+w,y-top+h))
        except Exception:
            return
        with self.learn_lock:
            seen=self.learned.setdefault(s['id'],[])
            self.learn_serial+=1
            key=f'learned:{s["id"]}:{self.learn_serial}'
            self.templates[key]=Model(image)
            self.p['images'][key]=dict(name='learned',dpi=r.get('dpi',96))
            seen.append(key)
            for old in seen[:-3]:
                # Forget the oldest look completely (another thread may still
                # hold its Model; it only stops being searched for).
                self.templates.pop(old,None)
                self.p['images'].pop(old,None)
            del seen[:-3]

    def probe_learned(self,s,frame,origin,cancel):
        from recognition_multiscale import exact_anchors
        pixels=None
        with self.learn_lock:
            keys=list(self.learned.get(s['id'],[]))
        for key in reversed(keys):
            model=self.templates.get(key)
            if model is None:
                continue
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
        scoped_frame=shared_frame is not None and exact_frame is None and 'scope_rect' in shared_frame.info
        if scoped_frame:
            # P0-01: the board read only the run scope; the frame says where it is.
            desktop_rect=tuple(shared_frame.info['scope_rect'])
        elif self.native_capture and (roi is None or shared_frame is not None):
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
        if exact_frame is None and desktop_rect is not None and (frame.size!=tuple(desktop_rect[2:]) or (not scoped_frame and bounds()!=desktop_rect)):
            raise CaptureError('화면 배치 변경 중 · 캡처를 다시 확인해요')
        if exact_frame is None and shared_frame is not None and roi:
            ox,oy=desktop_rect[:2] if desktop_rect is not None else (0,0)
            x,y,w,h=roi
            from recognition import shared_part
            frame=shared_part(frame,(x-ox,y-oy,x-ox+w,y-oy+h))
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
                    raise CaptureError('화면 배치 변경 중 · 캡처를 다시 확인해요')
            # The remembered size is part of the search: an empty result made
            # without it must not stand for a search with it (dirty tiles).
            key = (image or s['image'],tuple(origin),repr(regions),tuple(s['scales']),
                   s['threshold'],tuple(s['offset']),budget,quick,s.get('color_match',True),heavy,
                   self.preferred_scale(image or s['image']))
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
                options=dict(budget=budget,quick=quick,fast=True,
                             color=s.get('color_match',True),heavy=heavy)
                prefer=self.preferred_scale(image or s['image'])
                if prefer:
                    options['prefer']=prefer
                from recognition import shared_frames, _SHARED
                from frame_hub import HUB
                # D01/D06: the preparation of this screen read is shared by
                # every search on it (other steps, other tabs), unless a board
                # already shares it through its own frame.
                with shared_frames(HUB.cache(frame)) if _SHARED.get() is None else nullcontext():
                    r=self.search_changed(frame,template,regions,origin,s,source_dpi,key,cancel,options)
                self.remember_scale(image or s['image'],r)
                if len(results)>=48:
                    results.pop(next(iter(results)))
                if not r.get('unanswered'):
                    results[key]=r.copy()
            else:
                r=r.copy()
        else:
            r=match(frame,template,s['threshold'],s['scales'],s['offset'],cancel,
                    color=s.get('color_match',True))
            if r['found'] and getattr(template,'expected_text',''):
                # F5 'text only': the same phrase check as gate.judge.
                from gate import phrase_check
                from recognition import _result, _full_box, REFUSAL_TEXT
                failed=phrase_check(np.asarray(frame),template.expected_text,_full_box(r,template))
                if failed:
                    r=_result('incomplete' if failed=='text_unread' else 'not_found',REFUSAL_TEXT[failed])
            if r['box'] and roi:
                x,y,w,h=r['box']; px,py=r['point']
                r.update(box=(x+roi[0],y+roi[1],w,h),point=(px+roi[0],py+roi[1]))
        used_origin=tuple(roi[:2]) if roi else (tuple(origin) if self.native_capture else (0,0))
        self.probe_cache.frame=(frame,roi,used_origin)
        if diagnostic:
            self.last_frame=frame
            self.last_origin=used_origin
            self.last_detection=r
            # Only a read of the whole desktop may be shared with the precise
            # search (core_wait): a run scope, a step area or the crop near an
            # anchor is not one (review 12-22).
            self.last_whole=exact_frame is None and roi is None
        return r
    def drop_looks(self):
        """This thread's work is over: let go of the screens it kept to
        compare the next look with (12-24). A pool thread kept up to three
        screens and DIRTY_BYTES of change records until its next work, on
        another screen by then: 40-60 whole screens with 8 nodes."""
        kept=getattr(self.__dict__.get('probe_cache'),'__dict__',{})
        for name in ('frame','banks','dirty','dirty_pixels'):
            kept.pop(name,None)
    def remember_scale(self,name,r):
        """F01: the size an image was last found at on this screen (e.g. 1.25 on
        a 125 % monitor). The next search tries that size first; if it is not
        there the usual sizes follow, so a wrong memory only costs one look.
        Only found results count: a miss or a hold never changes it, and the
        registered image itself is never changed."""
        if not r.get('found') or r.get('method') in ('learned','uia'):
            return
        scale=r.get('scale') or 1
        if abs(scale-1)>=.03 and .2<=scale<=4:
            # Kept when the image is later found at its own size (that size is
            # always tried anyway): before 2026-12-18 a 1.0 find erased it and
            # the next 125 % appearance of the same button was missed.
            self.scale_memory[name]=round(float(scale),4)
            # The same screen most likely shows other images at this size too.
            self.scale_memory[SCREEN_SCALE]=(round(float(scale),4),time.monotonic())
    def preferred_scale(self,name):
        """F01: the size tried first: this image's own last non-1 size, else
        the size another image was last found at on this screen (within
        SCREEN_SCALE_AGE s). Only a first look: the usual sizes follow."""
        if getattr(self,'no_prefer',False):
            return None
        own=self.scale_memory.get(name)
        if own:
            return own
        shared=self.scale_memory.get(SCREEN_SCALE)
        if shared and time.monotonic()-shared[1]<=SCREEN_SCALE_AGE:
            return shared[0]
        return None
    def unread(self,r,before):
        """T134: 'not there' while the text reader gave no answer is no proof: undecided, and never kept for a screen
        that stays the same (the picture stayed unfound, and a condition took its 'otherwise')."""
        import text_ocr
        if r.get('found') or r.get('status')!='not_found' or text_ocr.missed()==before:
            return r
        from recognition import REFUSAL_TEXT
        return dict(r,status='incomplete',reason=REFUSAL_TEXT['text_unread'],code='text_unread',unanswered=True)
    def search_changed(self,frame,template,regions,origin,s,source_dpi,key,cancel,options):
        """search_regions, but only over the changed part of the screen when
        the last search of this same area found nothing (see dirty_tiles)."""
        from dirty_tiles import changed_rects, empty, margin_for, regions_for
        from gate import refused_places
        import recognition_large, text_ocr
        args=(s['scales'],source_dpi,s['threshold'],s['offset'],cancel)
        before=text_ocr.missed()
        if options.get('quick') is True and recognition_large.of(template):
            # The whole screen is looked over for a large picture in about the
            # time it takes to see what changed on it; no old screen is kept.
            return self.unread(search_regions(frame,template,regions,origin,*args,**options),before)
        store=getattr(self.probe_cache,'dirty',None)
        if store is None:
            store=self.probe_cache.dirty={}
        cached=getattr(self.probe_cache,'dirty_pixels',None)
        if cached is not None and cached[0] is frame:
            pixels=cached[1]
        else:
            from recognition import shared_pixels
            pixels=shared_pixels(frame)      # the searches' own array, not a second copy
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
                    trial=self.unread(search_regions(frame,template,part,origin,*args,**options),before)
                    # A finished search of the changed part that accepted
                    # nothing (look-alikes rejected included) leaves the whole
                    # area empty: the rest had nothing before. A hit, a hold or
                    # an unfinished search is checked on the whole area.
                    if empty(trial) or trial.get('status')=='not_found':
                        r=old[1].copy()
                        # What was refused in this part now, and elsewhere before.
                        # (Forgotten only where this search saw it whole: a place
                        # cut by the edge of the part cannot be found in it.)
                        inside=lambda b: any(
                            x<=b[0] and b[0]+b[2]<=x+w and y<=b[1] and b[1]+b[3]<=y+h
                            for x,y,w,h in (p_['rect'] for p_ in part))
                        places=refused_places(trial)+[b for b in refused_places(old[1]) if not inside(b)]
                        r.pop('refused_boxes',None)
                        if places:
                            r['refused_boxes']=places
        if r is None:
            r=self.unread(search_regions(frame,template,regions,origin,*args,**options),before)
        if empty(r):
            store.pop(key,None)
            store[key]=(pixels,r.copy())
            # Of one area only the newest DIRTY_SCREENS (key[1:3]: its place).
            area=lambda k:k[1:3] if isinstance(k,tuple) else None
            same=[k for k in store if area(k)==area(key)]
            newest=list(dict.fromkeys(id(store[k][0]) for k in reversed(same)))[:DIRTY_SCREENS]
            for k in same:
                if id(store[k][0]) not in newest:
                    store.pop(k)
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
        self.confirmed=self.paused_time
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
        # A forgotten learned look falls back to the registered image.
        model=self.templates.get(previous.get('image') or s['image']) or self.templates[s['image']]
        if not frame.getbbox():
            if s['kind']!='condition' and model.silhouette is not None:
                return None
            raise CaptureError('화면 판정 불가: 검은 화면')
        local = dict(previous,box=(x-left,y-top,w,h))
        result=recheck(frame,model,local,s['threshold'],s['offset'],
                       lambda:self.check(False),color=s.get('color_match',True))
        if not result['found']:
            diagnostics.refuse(s['id'],diagnostics.code_of(result))
            return None
        px,py=result['point']
        return px+left,py+top

    def area(self,s):
        """Search rectangle inside the project's run scope (P0-01): a step's
        own scope only narrows it. None means every monitor (no run scope)."""
        import run_scope
        return run_scope.narrow(self.step_area(s),self.scope_limit())

    def scope_limit(self):
        """P0-01: the rectangle the run may use now, None without a limit;
        OutOfScope when its monitor or window is gone."""
        scope=self.p.get('run_scope')
        if scope is None:
            return None
        import run_scope
        if self.layout is not None:
            _,displays,find_rect=self.layout()
        else:
            from desktop import monitors
            from window_scope import window_rect
            displays,find_rect=monitors(),window_rect
        return run_scope.allowed(scope,displays,find_rect)

    def step_area(self,s):
        """The step's own search rectangle: the remembered window when it is
        limited to it, otherwise the selected region (None: every monitor)."""
        if s.get('window_scope') and s.get('window'):
            from desktop import bounds
            from window_scope import find_window
            rect = find_window(s['window'], bounds())
            if rect is None:
                raise WindowMissing('대상 창을 기다리는 중이에요')
            return rect
        if not (s.get('monitor') or s.get('roi_rel')) or s['id'] in self.scope_override:
            return s['roi']
        from search_scope import resolve, MISSING
        if self.layout is not None:
            desktop_rect,displays,find_rect=self.layout()
        else:
            from desktop import bounds, monitors
            from window_scope import window_rect
            desktop_rect,displays,find_rect=bounds(),monitors(),window_rect
        rect,note=resolve(s,desktop_rect,displays,find_rect)
        if rect is MISSING:
            # P0-01: a monitor that is gone is not 'every monitor'.
            raise WindowMissing(note)
        if note and s['id'] not in self.scope_notes:
            self.scope_notes.add(s['id'])
            self.emit('log',f'{s["name"]} · {note}')
        return rect
