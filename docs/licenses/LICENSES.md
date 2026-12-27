# 라이선스 관리표 (v68 연구, 2026-12-21 확인)

향후 무료 배포와 유료 판매 가능성을 전제로 자료·모델·라이브러리·글꼴·아이콘을 하나씩 확인했다.

## 등급과 규칙

| 등급 | 뜻 | 사용 규칙 |
|---|---|---|
| A | 상업 이용과 배포 조건이 확인된 자료 | 정식 배포 후보 모델의 학습에 쓸 수 있는 유일한 등급 |
| B | 연구 전용 또는 비상업 이용만 가능한 자료 | 허용 범위의 연구 비교에만 쓴다. 배포 후보의 학습·추가 학습에 섞지 않는다 |
| C | 출처나 이용 조건이 불명확하거나 제한된 자료 | 쓰지 않는다. 확인되면 등급을 다시 매긴다 |

## 확인 근거

- 웹 문서: 2026-12-21 공식 페이지 확인(T40 조사). ImageNet 페이지는 접속 시간 초과로 검색 결과 요약과 미러 문구로 확인했다.
- 라이브러리: 설치된 패키지의 메타데이터(License 필드·분류자)로 확인했다. 각 저장소의 LICENSE 원문은 배포 전에 한 번 더 대조한다.

## 1. v67 제품에 들어가는 것 (EXE 포함 대상)

| 항목 | 판 | 라이선스 | 상업 이용 | EXE 포함 | 소스 공개 의무 | 표시 의무 | 확인 URL | 등급·조치 |
|---|---|---|---|---|---|---|---|---|
| Python 런타임 | 3.14 | PSF | 가능 | 가능 | 없음 | 라이선스 사본 동봉 | https://docs.python.org/3/license.html | A |
| Tcl/Tk(tkinter) | Python 동봉 | Tcl/Tk(BSD 계열) | 가능 | 가능 | 없음 | 고지 | https://www.tcl.tk/software/tcltk/license.html | A |
| numpy | 2.5.2 | BSD-3-Clause 외(0BSD, MIT, Zlib, CC0). OpenBLAS(BSD), gfortran 런타임(GCC 런타임 예외) 동봉 | 가능 | 가능 | 없음 | 고지 | https://pypi.org/project/numpy/ | A |
| opencv-python | 5.0.0.93 | Apache-2.0. 동봉 DLL opencv_videoio_ffmpeg는 FFmpeg(LGPL-2.1) | 가능 | 가능 | 본체 없음. FFmpeg DLL은 LGPL 고지·교체 가능성 필요 | LICENSE.txt, LICENSE-3RD-PARTY.txt 동봉 | https://pypi.org/project/opencv-python/ | A. **12-22 조치: 빌드에서 ffmpeg DLL 제외**(ImageMacro.spec, 앱은 영상을 읽지 않음) → LGPL 의무 없음 |
| Pillow | 12.3.0 | MIT-CMU(HPND). libjpeg, zlib, libpng, FreeType(FTL) 동봉 | 가능 | 가능 | 없음 | 고지 | https://pypi.org/project/pillow/ | A |
| pynput | 1.8.2 | **LGPL-3.0** | 가능 | 조건부 | 자체 코드는 없음. 단 LGPL 의무가 있음: 고지, 해당 라이브러리 소스 제공, 사용자가 교체할 수 있게 하기 | LGPL 전문 동봉 | https://pypi.org/project/pynput/ | **12-22 제거**: 자체 ctypes 코드 src/win_input.py로 대체, 빌드 제외(excludes) → 해당 없음 |
| pystray | 0.19.5 | **LGPL-3.0** | 가능 | 조건부 | pynput과 같음 | LGPL 전문 동봉 | https://pypi.org/project/pystray/ | **12-22 제거**: 자체 코드 src/win_tray.py로 대체, 빌드 제외 → 해당 없음 |
| pyautogui (+ MouseInfo, PyMsgBox, pyscreeze 등) | requirements에 있었음 | pyautogui BSD-3, **MouseInfo GPL-3.0+** | — | 조건부 | MouseInfo가 들어가면 GPL 의무 | — | https://pypi.org/project/MouseInfo/ | **12-22 제거**: 제품 코드에서 쓰지 않음. requirements·lock에서 빼고 spec excludes에 추가 → 해당 없음 |
| comtypes | 1.5.0 | MIT | 가능 | 가능 | 없음 | 고지 | https://pypi.org/project/comtypes/ | A |
| tkinterdnd2 (+ tkdnd) | 0.7.0 | MIT. tkdnd 바이너리는 BSD 계열 | 가능 | 가능 | 없음 | 고지 | https://pypi.org/project/tkinterdnd2/ | A. tkdnd 원문 라이선스는 배포 전 대조 |
| winrt-runtime 외 Windows.* 투영 6종 | 4.2.1 외 | MIT | 가능 | 가능 | 없음 | 고지 | https://pypi.org/project/winrt-runtime/ | A |
| Windows.Media.Ocr | Windows 구성 요소 | 운영체제 기능 호출(재배포 안 함) | 가능 | 포함하지 않음 | 없음 | 없음 | — | A(호출만) |
| six | 1.17.0 | MIT | 가능 | 가능 | 없음 | 고지 | https://pypi.org/project/six/ | A |
| PP-OCRv5_mobile_det (src/models/words_find.onnx) | PaddlePaddle 공식 ONNX, 2026-12-24 | Apache-2.0(모델 카드 license: apache-2.0) | 가능 | 가능 | 없음 | 고지 | https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_onnx | A. 12-24부터 이름·문구 제안과 ‘글자만’ 확인에 사용. OpenCV로 실행(onnxruntime 없음) |
| korean_PP-OCRv5_mobile_rec (src/models/words_read.onnx, words.txt) | monkt/paddleocr-onnx, 2026-12-21 | Apache-2.0 | 가능 | 가능 | 없음 | 고지 | https://huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec | A. 위와 같음 |
| 배경 지우기 모델 (src/models/cutout.onnx) | 직접 학습, 2026-12-24 | 자체 저작물. 학습 자료는 전부 A등급(CC0·MIT·Apache-2.0·OFL) | 가능 | 가능 | 없음 | 없음 | DATA_SOURCES.md, MODEL_HISTORY.md | A |
| PyInstaller 부트로더 | 6.22.3 | GPL-2.0+ 와 배포 예외(어떤 라이선스의 프로그램도 배포 가능) | 가능 | 가능 | 자체 코드 없음 | 없음 | https://pyinstaller.org/en/stable/license.html | A |
| 앱 아이콘 src/image-macro.ico | 2026-12-27 | 자체 저작물. release/draw_icon.py로 직접 그림(그전 그림의 출처 기록이 없어 새로 그렸다) | 가능 | 가능 | 없음 | 없음 | release/draw_icon.py | A |
| 화면 글꼴 | 실행 시 Windows 글꼴 사용 | Windows 사용 허락 | 포함하지 않음 | — | — | — | — | 해당 없음(포함하지 않음) |

## 2. v67 시험 자료 (EXE에 넣지 않음)

| 항목 | 내용 | 라이선스 | 등급·조치 |
|---|---|---|---|
| benchmarks/local_images 사진 500 + 보류 200 | Commons 490장, 로컬 그림 210장 | 파일별 Commons 라이선스(manifest.json에 기록) | 평가 전용. 학습·배포에 쓰지 않음. Git 제외 유지 |
| S8 시험 | malgun.ttf로 그린 글자(실행 시 생성) | Windows 글꼴 화면 표시 | 평가 전용(B 취급) |

## 3. v68 연구에서 받은 외부 자료

| 항목 | URL | 상업 이용 | AI 학습 | 추가 학습·수정 | 학습 결과 배포 | EXE 포함 | 원본 재배포 | 소스 공개 의무 | 표시 의무 | 등급 |
|---|---|---|---|---|---|---|---|---|---|---|
| Noto Sans KR 외 OFL 글꼴 7종 | https://github.com/google/fonts/tree/main/ofl | 가능 | 가능(렌더링 결과는 OFL 대상 아님. 학습을 직접 언급하는 문구는 없음) | 해당 없음 | 가능(위 해석) | 글꼴 자체를 넣으면 OFL.txt 동봉 | 가능(단독 판매 불가) | 없음 | 글꼴 동봉 시 저작권·OFL 고지 | A |
| Material Icons(글꼴 3종) | https://github.com/google/material-design-icons | 가능 | 가능 | 가능 | 가능 | 가능 | 가능 | 없음 | Apache-2.0 고지(출처 표시는 선택) | A |
| korean_PP-OCRv5_mobile_rec ONNX (monkt/paddleocr-onnx) | https://huggingface.co/monkt/paddleocr-onnx , 원본 https://huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec | 가능 | 가능 | 가능(미세조정) | 가능 | 가능 | 가능 | 없음 | Apache-2.0 고지 | A |
| onnxruntime | https://pypi.org/project/onnxruntime/ | 가능 | — | — | — | 가능 | 가능 | 없음 | MIT 고지 | A |
| PyTorch / torchvision(학습 도구만) | https://github.com/pytorch/pytorch | 가능 | — | — | — | 넣지 않음(학습 전용) | — | 없음 | — | A(도구) |
| torchvision MobileNetV3 ImageNet 가중치 | https://docs.pytorch.org/vision/stable/models.html | 미확인(ImageNet 조건 상속 가능성) | 연구 비교만 | — | 불가 취급 | 넣지 않음 | — | — | — | B. 기준선 비교에만 사용 |
| ImageNet | https://image-net.org/download.php | 불가(비상업 연구·교육) | 연구만 | — | 불가 취급 | 불가 | 불가 | — | — | B. 받지 않음 |
| AI Hub 한국어 글자체 | https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=81 | 연구개발 허용, 판매 등은 별도 협의 | 학습용 허용 | — | 명시 없음 | 불가 취급 | 불가 | — | NIA 출처 표시 | B. 로그인·승인 필요라 받지 않음(대리 신청 안 함) |
| Windows 글꼴(malgun 등) | — | 화면 표시 허락 | **학습 이용 조건 미확인** | — | — | 넣지 않음 | 불가 | — | — | 학습에는 C(사용 안 함). 평가 화면 그리기만 |
| MaaAI | https://github.com/MaaAssistantArknights/MaaAI | MIT | 방법만 참고 | — | — | — | — | 없음 | — | 참고(코드·자료 미사용) |
| MaaFramework | https://github.com/MaaXYZ/MaaFramework | LGPL-3.0 | — | — | — | 쓰지 않음 | — | 링크 시 LGPL 의무 | — | 참고만 |

## 4. 모델별 등급

| 모델 | 학습 자료 등급 | 배포 후보 자격 | 비고 |
|---|---|---|---|
| sia_own2 (자체) | A만 | 있음 | MODEL_HISTORY.md |
| sia_mix2 (자체+외부) | A만 | 있음 | 이번 비교의 최고 모델. 제품 미적용(보류) |
| MobileNetV3 고정 특징 | B(ImageNet 가중치) | 없음 | 연구 기준선만 |
| korean_PP-OCRv5 ONNX | 원 개발사 학습, Apache-2.0 | 있음 | 오인식 위험으로 보류 확인 용도 불가(본문 참고) |

## 5. 배포 적합 판정 (현재 v67 + v68 연구물)

| 구분 | 무료 배포 | 유료 판매 |
|---|---|---|
| v67 EXE 구성(배포본) | 조건부 가능: LGPL(pynput, pystray, FFmpeg DLL) 고지와 THIRD_PARTY_NOTICES 동봉 필요, 아이콘 출처 확인 필요 | 조건부 가능: 위 조건에 더해 LGPL 라이브러리 교체 가능성 필요. 아이콘 출처 확인 전에는 판매 보류 |
| 12-22 작업 트리(미배포) | 가능: LGPL 구성요소 없음. THIRD_PARTY_NOTICES 동봉(spec에 포함). 아이콘 출처 확인 필요 | 가능: 소스 공개 의무 있는 구성요소 없음. **아이콘 출처 확인 전에는 판매 보류**. 실제 EXE 폴더 대조는 빌드 때 확인(미실시) |
| v68 A등급 모델(sia_mix2) | 가능(학습 자료 A만) | 가능(같음). 단 제품 적용은 성능 기준 미달로 보류 |
| 한국어 OCR ONNX | 가능(Apache-2.0 고지) | 가능(같음). 제품 적용은 보류 |
| B·C 자료 | 불가 | 불가 |
