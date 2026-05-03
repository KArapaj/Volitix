# Volleyball Analytics

## Overview
The Volleyball Analytics project is a comprehensive application designed to analyze volleyball game footage using advanced machine learning techniques. It provides insights into player actions, game states, and team performance, making it an invaluable tool for coaches, analysts, and enthusiasts.

## Architecture
- **Backend**: FastAPI application utilizing SQLAlchemy ORM with SQLite for data management.
- **Frontend**: Built with React and TypeScript, leveraging Vite for a fast development experience.
- **Machine Learning Pipeline**: Incorporates YOLO for action detection, VideoMAE for game state classification, and YOLO-pose for player tracking.
- **Workers**: Includes scripts for video processing, team attribution, and jersey color extraction.

## Key Features
- Upload and analyze volleyball match videos.
- Real-time action detection and game state classification.
- Player tracking with jersey color detection.
- Comprehensive analytics dashboard for visualizing game statistics.

## Getting Started

### Prerequisites
- Python 3.8 or higher
- Node.js and npm
- Redis server

### Installation
1. Clone the repository:
   ```
   git clone https://github.com/yourusername/volleyball-analytics.git
   cd volleyball-analytics
   ```

2. Set up the backend:
   - Navigate to the backend directory:
     ```
     cd src/vb_backend
     ```
   - Install dependencies:
     ```
     pip install -r requirements.txt
     ```

3. Set up the frontend:
   - Navigate to the frontend directory:
     ```
     cd ../frontend
     ```
   - Install dependencies:
     ```
     npm install
     ```

4. Configure environment variables:
   - Copy the `.env.example` to `.env` and update the settings as needed.

### Running the Application
- Start the backend server:
  ```
  uvicorn src.vb_backend.app:app --reload
  ```

- Start the frontend development server:
  ```
  cd frontend
  npm run dev
  ```

### Usage
- Upload videos through the frontend interface.
- Monitor processing status and view analytics in real-time.
- Access detailed statistics and player tracking information.

## Contributing
Contributions are welcome! Please open an issue or submit a pull request for any enhancements or bug fixes.

## License
This project is licensed under the MIT License. See the LICENSE file for more details.