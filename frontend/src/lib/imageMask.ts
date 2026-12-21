/** Square dilation of a binary RGBA mask, preserving original coordinates. */
export function expandMaskPixels(
  pixels: Uint8ClampedArray,
  width: number,
  height: number,
  radius: number,
): Uint8ClampedArray {
  if (
    !Number.isInteger(radius) ||
    radius < 0 ||
    !Number.isInteger(width) ||
    !Number.isInteger(height) ||
    width < 1 ||
    height < 1 ||
    width * height > 16_000_000 ||
    pixels.length !== width * height * 4
  ) {
    throw new Error("Invalid mask dimensions or expansion radius");
  }
  const stride = width + 1;
  const summed = new Uint32Array(stride * (height + 1));
  for (let y = 0; y < height; y++) {
    let row = 0;
    for (let x = 0; x < width; x++) {
      row += pixels[(y * width + x) * 4] >= 128 ? 1 : 0;
      summed[(y + 1) * stride + x + 1] = summed[y * stride + x + 1] + row;
    }
  }
  const output = new Uint8ClampedArray(pixels.length);
  for (let y = 0; y < height; y++) {
    const top = Math.max(0, y - radius);
    const bottom = Math.min(height, y + radius + 1);
    for (let x = 0; x < width; x++) {
      const left = Math.max(0, x - radius);
      const right = Math.min(width, x + radius + 1);
      const count =
        summed[bottom * stride + right] -
        summed[top * stride + right] -
        summed[bottom * stride + left] +
        summed[top * stride + left];
      const index = (y * width + x) * 4;
      output[index] =
        output[index + 1] =
        output[index + 2] =
          count > 0 ? 255 : 0;
      output[index + 3] = 255;
    }
  }
  return output;
}
