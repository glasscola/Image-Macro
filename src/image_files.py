from pathlib import Path
from PIL import Image,ImageOps,UnidentifiedImageError
import cv2
import numpy as np

MAX_SIDE=8000
# What the file window offers first; the content decides, not the name.
IMAGE_TYPES=('png','apng','jpg','jpeg','jfif','webp','bmp','dib','gif','tif','tiff','avif','ico','icns','qoi','tga','ppm','pcx','jp2','dds')
MAX_ALPHA=4_000_000     # pixels: compared as decimals, 16 bytes each


def check_size(source):
    """From the header, before any pixels are unpacked."""
    if max(source.size)>MAX_SIDE:
        raise ValueError('이미지는 가로·세로 4~8,000픽셀이어야 해요.')


def right_size(image):
    if min(image.size)<4 or max(image.size)>MAX_SIDE:
        raise ValueError('이미지는 가로·세로 4~8,000픽셀이어야 해요.')


def load_image(path):
    """Identify by file content, normalize orientation and flatten transparency."""
    try:
        with Image.open(path) as source:
            check_size(source)
            image=ImageOps.exif_transpose(source)
            if 'A' in image.getbands() or 'transparency' in image.info:
                rgba=image.convert('RGBA')
                white=Image.new('RGBA',rgba.size,'white')
                return Image.alpha_composite(white,rgba).convert('RGB')
            return image.convert('RGB')
    except UnidentifiedImageError as error:
        payload=np.frombuffer(Path(path).read_bytes(),dtype=np.uint8)
        decoded=cv2.imdecode(payload,cv2.IMREAD_COLOR) if len(payload) else None
        if decoded is not None:
            return Image.fromarray(cv2.cvtColor(decoded,cv2.COLOR_BGR2RGB))
        if Path(path).suffix.lower().lstrip('.') in IMAGE_TYPES:
            raise ValueError('그림 파일이 손상되어 열 수 없어요. 원래 그림을 다시 저장해서 넣어 주세요.') from error
        raise ValueError('이 파일 형식은 열 수 없어요. 그림을 화면에 띄운 뒤 ‘이미지 캡처’로 넣으세요.') from error


def load_alpha(path):
    """Opacity of a transparent image file as an 'L' picture, or None. Kept
    whole, so the picture is found on any background (recognition_matte)."""
    try:
        with Image.open(path) as source:
            if source.width*source.height>MAX_ALPHA:
                return None             # registered as before, without it
            image=ImageOps.exif_transpose(source)
            if 'A' in image.getbands() or 'transparency' in image.info:
                alpha=image.convert('RGBA').getchannel('A')
                return alpha if alpha.getextrema()[0]<250 else None
    except (UnidentifiedImageError,OSError,ValueError):
        pass
    return None


def load_mask(path):
    """Mask from a transparent image file (alpha < 128 = ignored), or None.
    load_image still returns the picture flattened on white, as before."""
    try:
        with Image.open(path) as source:
            image=ImageOps.exif_transpose(source)
            if 'A' in image.getbands() or 'transparency' in image.info:
                from masks import from_alpha, problem
                mask=from_alpha(image.convert('RGBA'))
                return None if mask is None or problem(mask) else mask
    except (UnidentifiedImageError,OSError,ValueError):
        pass
    return None


def file_row(path):
    """An image file as App.asset() takes it."""
    mask=load_mask(path)
    image=load_image(path)
    right_size(image)
    return dict(image=image,name=Path(path).stem[:60] or '이미지',mask=mask,
                mask_source='alpha' if mask is not None else None,alpha=load_alpha(path))
