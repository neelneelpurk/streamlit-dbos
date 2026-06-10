from pathlib import Path

import setuptools

this_directory = Path(__file__).parent
long_description = (this_directory / "README.md").read_text(encoding="utf-8")

setuptools.setup(
    name="streamlit-dbos",
    version="0.1.0",
    author="streamlit-dbos contributors",
    description=(
        "A Streamlit custom component for visualizing and driving DBOS "
        "durable workflows, with human-in-the-loop (HITL) support."
    ),
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/neelneelpurk/streamlit-dbos",
    packages=setuptools.find_packages(exclude=["example", "example.*"]),
    include_package_data=True,
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: MIT License",
        "Framework :: Streamlit",
        "Operating System :: OS Independent",
    ],
    python_requires=">=3.9",
    install_requires=[
        "streamlit >= 1.20",
    ],
    extras_require={
        "dbos": ["dbos >= 2.0"],
        "example": ["dbos >= 2.0"],
    },
)
