"""Model definition (示意材料)."""
import argparse

parser = argparse.ArgumentParser()
parser.add_argument('--dropout', type=float, default=0.0)
parser.add_argument('--width-mult', type=float, default=1.0)

NUM_CLASSES = 10
INPUT_SIZE = 32
