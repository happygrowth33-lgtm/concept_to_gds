# Finite-domain review of the first-pass U lane

UA-1. Independently bound the pinned lane on every signed activation and weight byte, every high nibble and both scale signs. Check the packing and sign selection of all 32 RTL byte positions against an arithmetic endpoint definition, including zero.

UA-2. Establish the exact product, four-product and eight-product extrema with signed 16-, 18- and 19-bit temporaries. Check all finite binary16 encodings, both signed zeros, subnormals, the largest scales, and conservative binary32 RNE rounding through all eighty terms of the pinned 20-block row. Test the maximal input on real RTL and challenge the bounds and narrowing with mutants.

UA-3. Verify numeric key ordering including signed zero. Derive the threshold, inclusive survivor, stable-ID and sticky fault conditions under which a two-pass argmax implements the promised result. Identify which guarantees require the surrounding head, memory and controller.

This review uses the fixed original q8 HardFloat source and rounding order. IEEE binary32 round-to-nearest ties-to-even on conversion, multiplication and addition is the arithmetic primitive assumption. Source-level SAT, exact-integer enumeration and small directed RTL simulations have separate scopes.
