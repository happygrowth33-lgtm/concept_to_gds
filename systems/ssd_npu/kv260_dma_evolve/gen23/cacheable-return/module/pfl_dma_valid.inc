/* SPDX-License-Identifier: GPL-2.0-only */
static bool pfl_dma_valid(u32 rows, u32 batch, u32 bytes, u32 responses,
			  u32 fault)
{
	u32 results;
	u32 beats;
	u32 min_responses;

	if (fault)
		return false;

	if (rows < 1 || rows > 4096 || batch < 1 || batch > 8)
		return false;

	results = rows * batch;
	if (bytes != results * 8)
		return false;

	beats = (results + 1) / 2;
	min_responses = (beats + 15) / 16;

	if (responses < min_responses || responses > beats)
		return false;

	return true;
}
