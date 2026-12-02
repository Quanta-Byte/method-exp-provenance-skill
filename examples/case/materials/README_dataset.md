# Dataset notes (示意材料)

CIFAR-10 contains 60000 32x32 colour images in 10 classes.
Official split: 50000 training images and 10000 test images. There is no official validation split.
In our experiments 5000 images are held out from the training set as the validation set
(random hold-out, seed 42). Normalisation uses the channel mean and std of the training set.

Preprocessing: random crop with padding 4 and horizontal flip for training; only normalisation at test time.
