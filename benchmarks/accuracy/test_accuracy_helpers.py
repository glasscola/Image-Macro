from PIL import Image, ImageDraw, ImageFont
def button(text, color, scale=1.):
    font = ImageFont.truetype('malgunbd.ttf', max(6, round(16*scale)))
    l, t, r, b = font.getbbox(text)
    px, py = round(18*scale), round(9*scale)
    im = Image.new('RGB', (r-l+2*px, b-t+2*py), (30, 30, 34)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, im.width-1, im.height-1), radius=max(2, round(6*scale)), fill=color)
    d.text((px-l, py-t), text, font=font, fill='white'); return im
def icon(color, scale=1.):
    s = round(22*scale); im = Image.new('RGB', (s, s), (245, 245, 245))
    ImageDraw.Draw(im).polygon([(s//2, 3), (s-4, s-4), (3, s-4)], fill=color); return im
