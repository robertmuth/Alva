import PIL.Image
import PIL.ImageDraw
#
import media_player


def ImageFromRmsValues(values: list[float]) -> PIL.Image.Image:
    image = PIL.Image.new("1", (len(values), 48), 0)
    draw = PIL.ImageDraw.Draw(image)
    max_value = max(values)
    for x, value in enumerate(values):
        # height = round(min(max(value, 0), 1) * image.height)
        height = round(max(value, 0) / max_value * image.height)
        middle = image.height // 2
        if height:
            draw.line((x, middle - height // 2, x,
                      middle + height // 2 - 1), fill=1)
    return image



def ImageFromSpectrumValues(values: list[list[float]]) -> PIL.Image.Image:
    if not values or not values[0]:
        raise ValueError("No spectrum values were collected")
    bands = len(values[0])
    if any(len(column) != bands for column in values):
        raise ValueError("Spectrum columns have inconsistent band counts")
    image = PIL.Image.new("L", (len(values) + 2, bands + 2), 0)
    for x, column in enumerate(values):
        for band, magnitude in enumerate(column):
            intensity = round(255 * min(1.0, max(0.0,
                                                 (magnitude - media_player.SPECTRUM_MIN_DB) / -media_player.SPECTRUM_MIN_DB)))
            image.putpixel((x + 1, bands - band), intensity)
    PIL.ImageDraw.Draw(image).rectangle(
        (0, 0, image.width - 1, image.height - 1), outline="white", width=1)
    return image
