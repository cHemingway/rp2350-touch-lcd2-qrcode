#!/usr/bin/env python3
"""Generate a C header from a binary file (xxd -i style, but const)."""
import sys

def main():
    if len(sys.argv) != 4:
        print(f"Usage: {sys.argv[0]} <input> <output> <varname>", file=sys.stderr)
        sys.exit(1)

    inp, out, name = sys.argv[1], sys.argv[2], sys.argv[3]
    data = open(inp, "rb").read()

    with open(out, "w") as f:
        f.write(f"/* Auto-generated from {inp.split('/')[-1]} — do not edit */\n")
        f.write(f"#ifndef {name.upper()}_H\n#define {name.upper()}_H\n\n")
        f.write(f"static const unsigned char {name}[] = {{\n")
        for i in range(0, len(data), 16):
            chunk = data[i : i + 16]
            f.write("  " + ", ".join(f"0x{b:02x}" for b in chunk) + ",\n")
        f.write("};\n")
        f.write(f"static const unsigned int {name}_len = {len(data)};\n\n")
        f.write("#endif\n")

if __name__ == "__main__":
    main()
