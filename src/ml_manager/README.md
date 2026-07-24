# 🏐 ML Manager - Volleyball Analytics

Unified machine learning manager for volleyball analytics, providing seamless integration of multiple deep learning models for comprehensive video analysis.

## 🎯 Features

- **🚀 Automatic Model Downloads** - No manual setup required
- **🎭 Action Detection** - 6-class volleyball action recognition using YOLO
- **🏐 Ball Detection** - Real-time ball tracking and segmentation  
- **🏟️ Court Segmentation** - Volleyball court boundary detection
- **🎮 Game State Classification** - Play/no-play state detection using VideoMAE
- **👥 Player Tracking** - Multi-player detection and tracking
- **📊 Unified Interface** - Single class manages all models

## 🚀 Quick Start

```python
from ml_manager import MLManager

# Initialize with automatic weight download
manager = MLManager()

# Process a video frame
results = manager.process_frame(frame)

# Get specific detections
ball_detections = manager.detect_ball(frame)
actions = manager.detect_actions(frame)
court_mask = manager.segment_court(frame)
```

## 📦 Installation

```bash
# Install dependencies
pip install torch torchvision ultralytics transformers opencv-python pillow numpy pydantic pyyaml gdown

# Fix PyTorchVideo compatibility (IMPORTANT!)
pip uninstall pytorchvideo -y
pip install git+https://github.com/facebookresearch/pytorchvideo

# Or install from pyproject.toml
pip install -e .
```

## 🎯 Model Weights

Weights load from the local `weights/` directory. Auto-download of the original
upstream bundle ([Google Drive ZIP](https://drive.google.com/file/d/1__zkTmGwZo2z0EgbJvC14I_3kOpgQx3o/view))
is **opt-in** via `ML_AUTO_DOWNLOAD=1` — it would overwrite fine-tuned weights, so it
is disabled by default.

Manual download:
```python
from ml_manager.utils.downloader import download_all_models
download_all_models()
```

## 🔧 Configuration

### Using Default Settings
```python
from ml_manager import MLManager

# Uses default weight paths and auto-download
manager = MLManager()
```

### Custom Configuration
```python
from ml_manager import MLManager
from ml_manager.settings import ModelWeightsConfig

# Custom weights configuration
config = ModelWeightsConfig(
    ball_detection="custom/path/ball.pt",
    action_detection="custom/path/action.pt",
    court_detection="custom/path/court.pt",
    game_state="custom/path/game_state/"
)

manager = MLManager(weights_config=config)
```

### YAML Configuration
```python
from ml_manager import MLManager

# Load from YAML file
manager = MLManager(weights_config="config.yaml")
```

## 🎬 Usage Examples

### Basic Video Processing
```python
import cv2
from ml_manager import MLManager

manager = MLManager()

cap = cv2.VideoCapture("volleyball_video.mp4")
while True:
    ret, frame = cap.read()
    if not ret:
        break
    
    # Process frame with all models
    results = manager.process_frame(frame)
    
    # Visualize results
    annotated_frame = manager.visualize_results(frame, results)
    cv2.imshow("Results", annotated_frame)
    
    if cv2.waitKey(1) & 0xFF == ord('q'):
        break
```

### Individual Model Usage
```python
# Ball detection only
ball_results = manager.detect_ball(frame)

# Action detection only  
action_results = manager.detect_actions(frame)

# Court segmentation only
court_mask = manager.segment_court(frame)

# Game state classification (requires video sequence)
game_state_result = manager.classify_game_state(video_frames)
print(f"Predicted state: {game_state_result.predicted_class}")
print(f"Confidence: {game_state_result.confidence}")
```

### Batch Processing
```python
# Process multiple frames
frames = [frame1, frame2, frame3]
batch_results = manager.process_batch(frames)
```

## 📊 Output Format

```python
{
    "ball_detection": DetectionBatch,      # Ball positions and confidence
    "action_detection": DetectionBatch,    # Player actions and bounding boxes  
    "court_segmentation": np.ndarray,      # Court mask
    "game_state": GameStateResult,         # Play/no-play classification
    "player_tracking": List[PlayerKeyPoints]  # Player positions and keypoints
}
```

## 🔧 Advanced Configuration

### Device Selection
```python
# Use GPU
manager = MLManager(device="cuda")

# Use specific GPU
manager = MLManager(device="cuda:1")

# Use CPU
manager = MLManager(device="cpu")
```

### Performance Optimization
```python
# Initialize only needed models
from ml_manager.models import BallDetector, ActionDetector

ball_detector = BallDetector("weights/ball/weights/best.pt")
action_detector = ActionDetector("weights/action/weights/best.pt")
```

## 📝 Model Details

| Model | Type | Classes | Input Size | Framework |
|-------|------|---------|------------|-----------|
| Ball Detection | YOLOv8 Segmentation | 1 (ball) | 640x640 | Ultralytics |
| Action Detection | YOLOv8 Detection | 6 classes | 640x640 | Ultralytics |
| Court Segmentation | YOLOv8 Segmentation | 1 (court) | 640x640 | Ultralytics |
| Game State | VideoMAE | 3 states (play / no-play / service) | 48 frames | Transformers |

### Action Classes
Must match `VolleyballAction` in `enums.py` (the YOLO model's class names exactly —
there is NO "dig" class; the model was never trained on one):
1. **ball** - Ball detection
2. **block** - Defensive blocking
3. **receive** - Receiving/digging the ball
4. **set** - Setting the ball for attack
5. **spike** - Attacking/spiking motion
6. **serve** - Player serving the ball

## 🛠️ Development

### Project Structure
```
ml_manager/
├── models/           # Individual model classes
├── core/             # Data structures and tracking
├── settings/         # Configuration management
├── utils/            # Utilities (downloader, logger)
├── visualization/    # Visualization tools
└── training/         # Training utilities
```

### Testing
```bash
python -m pytest tests/
```

### Linting
```bash
black .
isort .
flake8 .
```

## 🆘 Troubleshooting

### Common Issues

1. **🎯 PyTorchVideo Compatibility Error** (⚡ **EASIEST SOLUTION**)
   ```
   ModuleNotFoundError: No module named 'torchvision.transforms.functional_tensor'
   ```
   
   **💡 Quick Fix** (Recommended):
   ```bash
   # Uninstall old pytorchvideo
   pip uninstall pytorchvideo -y
   
   # Install latest version from GitHub (fixes compatibility)
   pip install git+https://github.com/facebookresearch/pytorchvideo
   ```
   
   **📝 Alternative Manual Fix**:
   If you encounter this error in your own code, replace:
   ```python
   import torchvision.transforms.functional_tensor as F_t
   ```
   with:
   ```python
   import torchvision.transforms.functional as F_t
   ```

2. **🎯 Model Weights Missing**
   - Verify the `weights/` directory structure (see Model Weights above)
   - To fetch the upstream bundle: set `ML_AUTO_DOWNLOAD=1` or call
     `download_all_models()` — WARNING: overwrites existing files in `weights/`

3. **🐍 Import Errors**
   ```bash
   # Reinstall dependencies
   pip install -e .
   
   # Or check specific imports
   python -c "from ml_manager import MLManager; print('Success!')"
   ```

## 📄 License

MIT License - see LICENSE file for details.

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Submit a pull request

## 📞 Support

For issues and questions:
- Create an issue on GitHub
- Check the documentation
- Review the example code