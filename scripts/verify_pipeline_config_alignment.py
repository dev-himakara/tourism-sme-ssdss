import argparse
import sys
from pathlib import Path

# Add src to pythonpath dynamically so it can be run standalone
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tourism_ssdss.data.config_alignment import verify_pipeline_config_alignment

def main():
    parser = argparse.ArgumentParser(description="Verify DSS local config matches upstream pipeline config.")
    parser.add_argument("--pipeline-config", type=str, required=True, help="Path to pipeline config/settings.yaml")
    parser.add_argument("--dss-config", type=str, default="config/settings.yaml", help="Path to DSS config/settings.yaml")
    args = parser.parse_args()

    try:
        result = verify_pipeline_config_alignment(args.dss_config, args.pipeline_config)
        if not result.is_matched:
            print("FAILURE: Configuration mismatch found.", file=sys.stderr)
            print(result.message, file=sys.stderr)
            sys.exit(1)
        else:
            print("SUCCESS:", result.message)
            sys.exit(0)
    except Exception as e:
        print(f"ERROR: {str(e)}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
