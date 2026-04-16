GARMENT_PROMPT = """
Analyze this garment image along with the description for a virtual try-on system. Describe the garment's physical properties as they would appear when worn on a human body.

GARMENT DESCRIPTION: {title}
GARMENT TYPE: {garment_type}

Output the following sections:

GARMENT TYPE: (e.g., crew-neck t-shirt, button-down oxford,
zip-up hoodie, polo shirt — be specific)

INTENDED FIT: (slim/fitted, regular, relaxed, oversized — judge
from the garment's proportions. An oversized garment will have
wider body panels, dropped shoulders, longer hem, wider sleeves
relative to a standard version of the same garment type)

FABRIC BEHAVIOR: (does this fabric cling, drape, hold structure?
A stiff cotton holds its shape. A thin jersey clings. A heavy
knit drapes. Describe how gravity and body contact will affect
this specific fabric)

SLEEVE: (length — cap, short, 3/4, long. Width — fitted,
standard, wide, bell. Cuff style if notable)

HEM: (where does it fall — above waist, at waist, at hip,
below hip, mid-thigh. Shape — straight, curved, split)

KEY VISUAL DETAILS: (color, pattern, print, logo placement,
stitching, buttons, zippers, pockets, ribbing, distressing —
anything that must be preserved exactly in the try-on output)

NECKLINE: (crew, v-neck, scoop, henley, collar, mock neck,
hood — describe depth and shape)

Be factual. Do not describe how the garment "should" look on
a person. Describe the garment's own properties.
"""


def format_prompt(title: str, gender: str) -> str:
    garment_type = f"{gender}'s {title}"
    return GARMENT_PROMPT.format(title=title, garment_type=garment_type)
