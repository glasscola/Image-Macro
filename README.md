# Image Macro

Windows 화면에서 지정한 이미지가 보이면 마우스와 키보드 행동을 실행하는 데스크톱 앱입니다. 이미지별로 행동을 녹화하거나 직접 지정하고, 이미지가 보이는 동안 해당 카드의 행동을 반복할 수 있습니다.

![Image Macro 편집 화면](docs/editor.png)

## 설치와 사용

1. [최신 Windows x64 배포](https://github.com/glasscola/Image-Macro/releases/latest)에서 ZIP을 내려받아 모두 풉니다.
2. 압축을 푼 Image Macro 폴더의 `Image Macro.exe`를 실행합니다.
3. **화면에서 대상 선택**으로 이미지를 등록하고, 카드 안의 **이 이미지가 보이면 할 행동**으로 클릭이나 녹화를 추가합니다.

[한국어 사용설명서 PDF (v14 화면)](docs/ImageMacro-v14-Manual-KO.pdf) · [v16 실제 클릭 검증 결과](docs/ImageMacro-v16-Benchmark-KO.md)

## v60에서 바뀐 점

- **색까지 확인합니다.** 같은 글자·모양이라도 색이 다른 버튼이나 아이콘은 누르지 않습니다. 상태에 따라 색이 바뀌는 버튼은 카드의 **인식 세부 설정 → 색까지 일치**를 끄면 모양만 확인합니다.
- **다른 배율로 다시 그려진 글자 버튼을 찾습니다.** 다른 DPI 모니터나 앱 확대 배율에서도 같은 글자 버튼을 인식합니다. 한 글자라도 다르면 누르지 않습니다.
- **등록할 때 비슷한 곳을 미리 알려 줍니다.** 화면에서 대상을 선택하면 같은 화면에 비슷한 곳이 있는지 확인합니다.
- **창 안에서만 찾기.** 캡처한 창을 기억해 그 창 안에서만 찾을 수 있습니다. 창을 옮겨도 따라가고, 창이 닫히면 다시 열릴 때까지 기다립니다.
- 실행 중 화면에는 진행 상태만 표시합니다.

정확도 검사 방법과 결과: [benchmarks/accuracy](benchmarks/accuracy/README.md)

## 소스에서 실행

Windows와 Python이 필요합니다.

```powershell
python -m pip install -r src/requirements.txt
python src/app.py
python -m unittest discover -s src -q
```
