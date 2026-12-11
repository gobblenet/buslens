"""J1939 helpers shared by decoding and filtering."""


def pgn_of(frame_id: int) -> int:
    """J1939 parameter group number of a 29-bit ID (PDU1 drops the destination)."""
    pgn = (frame_id >> 8) & 0x3FFFF
    if ((pgn >> 8) & 0xFF) < 240:
        pgn &= 0x3FF00
    return pgn
