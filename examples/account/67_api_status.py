"""Check the API is up and see which model and API version it runs.

    UNFORGED_API_KEY=unf_... python 67_api_status.py
"""

from unforged import Unforged

platform = Unforged().platform

print("serving" if platform.health() else "not serving")
print(f"status: {platform.ready()}")
v = platform.versions()
print(f"model {v.model}, API version {v.api_version}, region {v.region}")
