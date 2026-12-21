"""Small visual validation set; each case requests a single simple motion."""

QUALITY_SUITE = "three-scene-base-quality-v1"
CASES = {
    "toy-car": {
        "image": "toy-car.png",
        "prompt": (
            "The red toy car rolls slowly forward to the right across the wooden table. "
            "Its wheels rotate naturally. Fixed camera, consistent daylight, unchanged car design."
        ),
        "review": [
            "The car rolls right and its wheels rotate rather than slide.",
            "Body shape, wheels, windows and proportions remain consistent.",
            "The background and table framing stay fixed; no hands appear.",
        ],
    },
    "cat": {
        "image": "cat.png",
        "prompt": (
            "The seated grey tabby cat slowly turns its head from looking slightly left "
            "toward the camera and blinks once. Its body and paws stay still on the rug. "
            "Fixed camera, consistent daylight, unchanged fur markings and room."
        ),
        "review": [
            "The head turns toward the camera with a natural blink.",
            "Face, eyes, ears, fur markings and paws retain consistent anatomy.",
            "The seated body and background geometry stay fixed.",
        ],
    },
    "pendulum": {
        "image": "pendulum.png",
        "prompt": (
            "The single yellow pendulum bob swings smoothly from its left starting "
            "position to the right and back. Its taut string keeps a constant length "
            "and remains attached to the top pivot. The rigid stand and table stay "
            "motionless. Fixed camera, consistent lighting, unchanged yellow sphere."
        ),
        "review": [
            "The bob follows a smooth arc and reverses naturally.",
            "One round bob, one taut constant-length string and a fixed pivot remain.",
            "The stand, table and wall geometry stay fixed.",
        ],
    },
}
