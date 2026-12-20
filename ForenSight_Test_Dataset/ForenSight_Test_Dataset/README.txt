ForenSight AI - Synthetic Digital Evidence Test Dataset
========================================================

Purpose
-------
A 30-file synthetic dataset for testing exact duplicate detection, near-duplicate
similarity, SHA-256 hashing, perceptual/content similarity, clustering and audit
workflows. All scenes, case references, logs and recordings are fictional.

Inventory
---------
30 evidence files: 10 originals, 8 additional exact byte-for-byte copies, and
12 additional near-duplicate copies. Categories: 10 images, 6 videos,
8 documents and 6 audio files.

Six intended groups (5 files each)
----------------------------------
IMG-G1: Photorealistic synthetic nighttime street CCTV image family.
IMG-G2: Photorealistic synthetic industrial storage-room CCTV image family.
VID-G3: Synthetic moving-object video family.
DOC-G4: Fictional Alder Row incident report family.
AUD-G5: Synthetic tonal/voice-like recording family.
CASE-G6: Five distinct evidence items associated with one fictional case bundle.
      This is a case-association group, not a same-modality duplicate family.

Classification and relationships
---------------------------------
UNIQUE: Original evidence item. Rows with a blank original_filename are
independent originals; CASE-G6 members are distinct original exhibits in one case.
EXACT_DUPLICATE: Byte-for-byte copy. SHA-256 must match the named original.
NEAR_DUPLICATE: Controlled edit, resize, crop, compression, re-encoding or
minor text change. SHA-256 must differ from the named original.

Important notes
---------------
* The manifest includes each file's SHA-256 digest as an additional validation
  field, plus the requested relationship metadata.
* Some cross-container formats are represented by real generated media files.
  DOC format is not included because reliable legacy .doc generation is not
  available in this environment; DOCX, PDF and TXT are supplied instead.
* The two image originals are photorealistic AI-generated fictional CCTV-style scenes; their resized, cropped, adjusted and compressed derivatives preserve the same underlying scene. The videos are short CCTV-style clips created from the photorealistic fictional
street and warehouse scenes with subtle camera movement and multiple encodings. Audio consists of generated
  synthetic tones with speech-like amplitude envelopes, not real speech or
  private recordings.
* Re-encoding across formats may affect detector behavior. A near-duplicate
  label describes intended provenance, not a guaranteed algorithmic match.
* expected_results.csv describes ground-truth relationships only. It does not
  claim that the tested application will detect every near-duplicate.

Validation performed
--------------------
The generator verified: exactly 30 evidence files; all files open/read; SHA-256
digests calculated for every evidence file; exact-copy hashes match; near-copy
hashes differ; manifest filenames match disk; and all six groups contain five
members. The ZIP includes the four category folders, manifest, expected results
and this README.
