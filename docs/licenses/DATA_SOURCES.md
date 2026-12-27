# 학습 데이터 출처 목록 (v68, 2026-12-21)

저장 위치는 저장소 밖 (저장소 밖 폴더)이며 Git에 넣지 않는다. 해시는 sha256 앞 16자리다.

## 받은 원본 (전부 A등급, 2026-12-21, 소량만 받음)

| 파일 | 출처 URL | 판 | 크기(B) | sha256(앞 16) | 쓰임 |
|---|---|---|---|---|---|
| notosanskr_NotoSansKR[wght].ttf | https://raw.githubusercontent.com/google/fonts/main/ofl/notosanskr/ | main, 2026-12-21 | 10,414,588 | 194018e6b2b293a7 | 자체 자료의 기본 글꼴 |
| notosanskr_OFL.txt | 같은 폴더 | | 4,388 | 1c05c68c34f97084 | 라이선스 원문 |
| nanumgothic_NanumGothic-Regular.ttf | …/ofl/nanumgothic/ | | 2,054,744 | 76f45ef4a6bcff34 | 외부 학습 |
| nanumgothic_NanumGothic-Bold.ttf | …/ofl/nanumgothic/ | | 2,073,868 | f96298f9fb18e364 | 외부 학습 |
| nanummyeongjo_NanumMyeongjo-Regular.ttf | …/ofl/nanummyeongjo/ | | 3,058,408 | 7ed9e8653a8ed042 | 외부 학습 |
| gowundodum_GowunDodum-Regular.ttf | …/ofl/gowundodum/ | | 7,229,088 | a6e457933227483a | 외부 학습 |
| dohyeon_DoHyeon-Regular.ttf | …/ofl/dohyeon/ | | 879,764 | 35644be7f28e0a68 | 외부 학습 |
| jua_Jua-Regular.ttf | …/ofl/jua/ | | 2,119,352 | 769677aef240bfc3 | 시험 전용(학습에 안 씀) |
| blackhansans_BlackHanSans-Regular.ttf | …/ofl/blackhansans/ | | 998,424 | 3196080928402668 | 시험 전용 |
| MaterialIcons-Regular.ttf + codepoints | https://raw.githubusercontent.com/google/material-design-icons/master/font/ | master, 2026-12-21 | 356,840 | ef149f08bdd2ff09 | 외부 아이콘 |
| MaterialIconsOutlined-Regular.otf + codepoints | 같은 폴더 | | 339,168 | b63fa9edd75e3c20 | 외부 아이콘 |
| MaterialIconsRound-Regular.otf + codepoints | 같은 폴더 | | 400,092 | bad85e5454b62881 | 외부 아이콘 |
| mdi/LICENSE | 저장소 최상위 | | 11,357 | 58d1e17ffe5109a7 | Apache-2.0 원문 |
| ocr/rec.onnx | https://huggingface.co/monkt/paddleocr-onnx/resolve/main/languages/korean/ | main, 2026-12-21 | 13,401,252 | 322f140154c820fc | OCR 비교(학습에 안 씀) |
| ocr/dict.txt, config.json, README.md | 같은 위치 | | 47,451 / 1,046 / 12,319 | a88071c68c017074 / aeba2e8f35dd5ca2 / 783815b2d4127bbd | 같음. config의 입력 높이 32는 틀림(실제 모델은 48) |

받지 않은 것: ImageNet(B), AI Hub(B, 로그인·승인 필요 · 대리 신청 안 함), Wikimedia 신규 자료(기존 v67 평가 사진만 회귀용으로 유지).

## 자체 생성 자료 (research/v68/gen_data.py, 시드 68)

- 문자열: 한국어 UI 단어, 영어 UI 단어, 숫자·시간·백분율·가격·배수·레벨 90개. S8 문자열 36개는 제외해 독립 평가로 남겼다.
- 비슷한 음성: 한글 초성·중성·종성 한 자 바꾸기(ㅏ/ㅓ, ㅗ/ㅜ, ㄱ/ㅋ, ㅇ/ㅁ, 받침 유무 등), 영문·숫자 바꾸기(O/0, l/1, 3/8, 1/7, 5/S 등).
- 아이콘: 자체 도형 아이콘 300개(시드별 고유), Material 아이콘 300개(세 스타일 공통 이름).
- 나누기: 변형 전에 문자열·아이콘 단위로 학습 70 / 검증 10 / 시험 20으로 나눴다. 같은 원본이 두 묶음에 들어가지 않는다.
- 변형: 배율 75·80·90·100·125·150·200%(배율 바꿔 다시 그리기 반, 그림 늘이기 반), 글자 10–24 px, 흰 바탕·색 바탕·복잡한 배경·어두운 테마(반전), 흰 윤곽선, 밝기·대비, 약한 흐림, 일부 가림, 상자 ±1 px 어긋남.
- 글자가 없는 글꼴 걸러내기: v1에서 Segoe UI에 한글이 없어 빈 네모끼리 비교된 결함이 있었다. v2부터 글자마다 글꼴에 있는지 확인한다. v1 결과는 무효로 처리했다.

| 묶음 (v2) | 쌍 수 | 외부 비율 | 같은 쌍 | 글자 쌍 | sha256(앞 16) |
|---|---|---|---|---|---|
| train_own | 40,000 | 0 | 20,121 | 29,930 | d3fba2f35ef95f7d |
| train_mix | 40,000 | 0.5 | 20,085 | 29,872 | e8e2ed9c6704c172 |
| val | 4,000 | 0.5 | 1,983 | 3,003 | 2a4595fb8bb50a9d |
| test (잠금) | 4,000 | 0.5 | 2,000 | 3,006 | 418871b75d3077d1 |

시험 묶음은 처음 보는 단어와 처음 보는 글꼴(Jua, Black Han Sans), 평가 전용 Windows 글꼴(malgun, malgunsl, segoeui)을 쓴다. 재생성 명령: (저장소 밖 폴더) research\v68\gen_data.py (저장소 밖 폴더) --pairs 40000` (약 40초).

# 배경 지우기 학습 자료 (2026-12-24)

저장 위치는 저장소 밖 (저장소 밖 폴더). 원본은 Git·EXE에 넣지 않는다. 사용자 정보는 보내지 않았다.

| 묶음 | 출처 | 판 | 라이선스 | 쓰임 |
|---|---|---|---|---|
| Kenney 게임 그림(2D·UI·아이콘 PNG 48,281장) | https://github.com/shorepine/kenney (원본 kenney.nl, 팩마다 License.txt) | 3694c687 | CC0-1.0 | 물건·버튼·아이콘 |
| Dungeon Crawl 타일(Nov-2015) | https://github.com/crawl/tiles (작가 동의가 확인된 묶음) | a6ea165 | CC0-1.0 | 작은 그림 |
| Fluent Emoji 3D PNG 1,595장 | https://github.com/microsoft/fluentui-emoji | 1ffb34c7 | MIT | 입체 아이콘 |
| Poly Haven 물건 그림 522장·배경 사진 1,006장(썸네일) | https://api.polyhaven.com/assets | 2026-12-24 | CC0-1.0 | 실물 물건·사진 배경 |
| Material Icons, OFL 글꼴 | 위 표 | 위 표 | Apache-2.0, OFL-1.1 | 단색 아이콘·글자 |

- kenney.nl 공식 사이트의 일괄 내려받기는 막혀 있어 우회하지 않고, 같은 CC0 묶음을 공개한 저장소를 썼다.
- 사전 학습 모델(U2Net 등)은 학습 자료 조건이 A등급으로 확인되지 않아 쓰지 않았다.
- 나누기: Kenney 12개 팩과 나머지 자료의 12%(파일 이름 규칙), 글꼴 2종은 시험 전용이다(`research/cutout/scenes.py`). Windows 글꼴은 시험 그림에만 썼다.

## 글꼴 추가 (2026-12-25, 배경 지우기 학습)

google/fonts 저장소의 `ofl/` 폴더에서만 받았다(모두 OFL-1.1, main, 2026-12-25). 저장 위치는 저장소 밖 (저장소 밖 폴더)이고 Git·EXE에 넣지 않는다. 글자 모양을 그리는 데만 쓰고 시험 그림에는 쓰지 않는다. `kr_`은 한글, `en_`은 영문 글꼴이다.

| 파일 | 폴더 | 크기(B) | sha256(앞 16) |
|---|---|---|---|
| Anton-Regular.ttf | ofl/anton | 170,812 | a4ba3a92350ebb03 |
| Bangers-Regular.ttf | ofl/bangers | 93,148 | 4160a7311de93426 |
| BebasNeue-Regular.ttf | ofl/bebasneue | 61,400 | 08e4623805102d81 |
| Exo2[wght].ttf | ofl/exo2 | 303,940 | 205a448676a2586f |
| FiraSans-Bold.ttf | ofl/firasans | 489,720 | a4d8e149ecdd4874 |
| FiraSans-Regular.ttf | ofl/firasans | 456,996 | c29556a2719bf613 |
| Inter[opsz,wght].ttf | ofl/inter | 876,576 | 29160a80ff49ddca |
| Lato-Bold.ttf | ofl/lato | 656,544 | 8a0aace75d33794e |
| Lato-Regular.ttf | ofl/lato | 656,568 | d636e4683231f931 |
| Lobster-Regular.ttf | ofl/lobster | 406,076 | d6568e697fd50ced |
| Merriweather[opsz,wdth,wght].ttf | ofl/merriweather | 4,628,080 | d0ed0e359e396af7 |
| Montserrat[wght].ttf | ofl/montserrat | 744,936 | 0f7b311b2f3279e4 |
| Nunito[wght].ttf | ofl/nunito | 276,932 | bb55a5ca5c204233 |
| OpenSans[wdth,wght].ttf | ofl/opensans | 532,636 | 36643644f318a812 |
| Orbitron[wght].ttf | ofl/orbitron | 38,576 | f42db2dd16e64225 |
| Oswald[wght].ttf | ofl/oswald | 172,088 | 5b38c246e255a12f |
| Pacifico-Regular.ttf | ofl/pacifico | 329,380 | 5b6c0d5334a7bf77 |
| PlayfairDisplay[wght].ttf | ofl/playfairdisplay | 300,724 | c40f2293766a503b |
| Poppins-Bold.ttf | ofl/poppins | 155,996 | 983676516167748b |
| Poppins-Regular.ttf | ofl/poppins | 160,316 | 7e65201e9b79159e |
| PressStart2P-Regular.ttf | ofl/pressstart2p | 118,204 | 034c77f1f05ec894 |
| Rajdhani-Bold.ttf | ofl/rajdhani | 400,680 | 691470dd3286a14e |
| Rajdhani-Regular.ttf | ofl/rajdhani | 377,860 | 6e1fc228a8318251 |
| Raleway[wght].ttf | ofl/raleway | 312,352 | 8bbcc3eb8275c388 |
| Righteous-Regular.ttf | ofl/righteous | 43,104 | 2ffb3fe5c27d7e65 |
| RussoOne-Regular.ttf | ofl/russoone | 39,124 | bc0abcc660bd8b7a |
| Silkscreen-Bold.ttf | ofl/silkscreen | 30,632 | 768476aa712d4f5c |
| Silkscreen-Regular.ttf | ofl/silkscreen | 32,220 | c845473330b94c20 |
| VT323-Regular.ttf | ofl/vt323 | 153,116 | cf4de751ada78cea |
| BagelFatOne-Regular.ttf | ofl/bagelfatone | 1,585,984 | 9286944032c5a9b2 |
| BlackAndWhitePicture-Regular.ttf | ofl/blackandwhitepicture | 9,606,352 | 4d72cd6de1f210b4 |
| CuteFont-Regular.ttf | ofl/cutefont | 1,027,936 | c403227fe6288a8c |
| Dokdo-Regular.ttf | ofl/dokdo | 2,150,860 | 5b3a3d8d28af31fa |
| Dongle-Bold.ttf | ofl/dongle | 4,476,536 | 944c498c0d1a1832 |
| Dongle-Regular.ttf | ofl/dongle | 4,458,600 | 2966e7a9d312a868 |
| EastSeaDokdo-Regular.ttf | ofl/eastseadokdo | 3,178,684 | 8cebb39d375134fd |
| Gaegu-Bold.ttf | ofl/gaegu | 2,962,664 | cc38a4af9506a452 |
| Gaegu-Regular.ttf | ofl/gaegu | 3,165,816 | aa52c98336f7c62e |
| GamjaFlower-Regular.ttf | ofl/gamjaflower | 12,615,444 | ece32819ed585363 |
| GasoekOne-Regular.ttf | ofl/gasoekone | 1,061,372 | 73a6b8e0d12a56f0 |
| GothicA1-Bold.ttf | ofl/gothica1 | 2,287,068 | 2e883fa0ae548000 |
| GothicA1-Regular.ttf | ofl/gothica1 | 2,295,400 | 211151bea98098c5 |
| Gugi-Regular.ttf | ofl/gugi | 990,856 | c0b1f979979cfc30 |
| Hahmlet[wght].ttf | ofl/hahmlet | 3,559,144 | 892bffe530255770 |
| HiMelody-Regular.ttf | ofl/himelody | 12,623,412 | 360d2c0a880918aa |
| IBMPlexSansKR-Bold.ttf | ofl/ibmplexsanskr | 2,875,584 | 9d82a8be5330f6d7 |
| IBMPlexSansKR-Regular.ttf | ofl/ibmplexsanskr | 2,797,100 | 5375037927031236 |
| KirangHaerang-Regular.ttf | ofl/kiranghaerang | 5,995,608 | d677d28d46698901 |
| NanumBrushScript-Regular.ttf | ofl/nanumbrushscript | 3,564,804 | 27ceaf578c96f594 |
| NanumGothicCoding-Bold.ttf | ofl/nanumgothiccoding | 2,246,168 | ac50d9e1a0ab6565 |
| NanumGothicCoding-Regular.ttf | ofl/nanumgothiccoding | 2,315,852 | a3939976d382ec93 |
| NanumPenScript-Regular.ttf | ofl/nanumpenscript | 3,201,664 | 6f0d1ab29c789401 |
| NotoSerifKR[wght].ttf | ofl/notoserifkr | 23,795,420 | 11f8d5de6f1b7919 |
| Orbit-Regular.ttf | ofl/orbit | 784,480 | 5d0206fb0a9e3eea |
| PoorStory-Regular.ttf | ofl/poorstory | 3,966,768 | 831ab87f7b5463f9 |
| SingleDay-Regular.ttf | ofl/singleday | 816,524 | 716ff67a4b0675b3 |
| SongMyung-Regular.ttf | ofl/songmyung | 2,035,300 | 7f90ab2025091156 |
| Stylish-Regular.ttf | ofl/stylish | 10,854,004 | 3ea2e4c9d0183fdc |
| Sunflower-Bold.ttf | ofl/sunflower | 746,300 | 6b033627817f6619 |
| Sunflower-Medium.ttf | ofl/sunflower | 770,536 | 6e216d6b2f77a850 |
| YeonSung-Regular.ttf | ofl/yeonsung | 2,511,004 | 49ac2a11009f5f58 |

## 그림 추가 (2026-12-25, 배경 지우기 학습)

저장 위치는 저장소 밖 (저장소 밖 폴더). 원본은 Git·EXE에 넣지 않고, 시험 그림에는 쓰지 않는다.

| 묶음 | 출처 | 판 | 라이선스 | 쓰임 |
|---|---|---|---|---|
| Noto Emoji 2D·3D PNG 128 (피부색 변형을 뺀 3,644장) | https://github.com/googlefonts/noto-emoji (`2D/png/128`, `3D/png/128`) | 3f09871a | README: 그림 자료 대부분 Apache-2.0, 글꼴과 저장소 LICENSE는 OFL-1.1, 국기는 퍼블릭 도메인 | 이모지·그림 |
| Superpowers asset packs (그림 2,177조각, 배경 59장) | https://github.com/sparklinlabs/superpowers-asset-packs | e8674a03 | CC0-1.0 | 게임 그림·게임 배경 |

- Superpowers의 3D 폴더는 쓰지 않았다. 시트 그림은 이어진 조각으로 나눠 썼다.
- 학습할 때만 색 바꾸기, 늘이기, 돌리기, 무늬 입히기로 모양을 늘린다(`scenes.py`의 `changed`).
