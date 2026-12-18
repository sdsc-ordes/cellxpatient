import argparse
from pathlib import Path

from cellxpatient import build, preprocess, serve


def existing_file(
    value: str,
) -> Path:
    path = Path(value)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"File not found: {path}")
    return path


def existing_path(
    value: str,
) -> Path:
    path = Path(value)
    if not path.exists():
        raise argparse.ArgumentTypeError(f"Path not found: {path}")
    return path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Preprocess a dataset, build a Vitessce config view from a YAML template or "
            "render a Vitessce config view from a JSON view file."
        )
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
        help="Sub-command to execute.",
    )

    preprocess_command = commands.add_parser(
        "preprocess",
        help=(
            "Preprocess a dataset for Vitessce: convert a Xenium output directory or a Visium "
            "sample to zarr format, or take a subset of an AnnData dataset. During "
            "preprocessing the expression matrix "
            "is stored as CSC sparse matrix for efficiency when rendering. "
            "Output paths should be relative to the data/processed directory."
        ),
    )
    _ = preprocess_command.add_argument(
        "--type",
        choices=["anndata", "xenium", "visium", "visium_hd"],
        required=True,
        help="Type of the input dataset.",
    )
    _ = preprocess_command.add_argument(
        "--input",
        required=True,
        type=existing_path,
        help=("Input dataset (.h5ad or .zarr for anndata, output directory for xenium, "
              "Space Ranger 'outs' directory or scanpy-style .h5ad for visium, Space Ranger "
              "'outs' directory with cell segmentation for visium_hd)."),
    )
    _ = preprocess_command.add_argument(
        "--output",
        default=None,
        type=str,
        help=("Output zarr store, to be used as `dataset_path` in view templates. If not provided, "
             "the output path name will be constructed from the input path and the output "
             "will be saved in ./data/processed"),
    )
    _ = preprocess_command.add_argument(
        "--subset",
        nargs=2,
        metavar=("COLUMN", "VALUE"),
        default=None,
        help="For AnnData only: take a subset where the obs column COLUMN equals VALUE.",
    )
    _ = preprocess_command.add_argument(
        "--umap",
        default="analysis/umap/gene_expression_2_components/projection.csv",
        type=str,
        help="For Xenium only: path to the UMAP projection CSV, relative to the Xenium directory.",
    )
    _ = preprocess_command.add_argument(
        "--clusters",
        default="analysis/clustering/gene_expression_graphclust/clusters.csv",
        type=str,
        help="For Xenium only: path to the clusters CSV, relative to the Xenium directory.",
    )
    _ = preprocess_command.add_argument(
        "--image",
        default=None,
        type=existing_file,
        help=("For Visium HD only, required: full-resolution H&E TIFF given to Space Ranger, "
              "which keeps it outside its output."),
    )
    _ = preprocess_command.add_argument(
        "--rotate",
        default=0,
        type=int,
        choices=[0, 90, 180, 270],
        help=("For Visium HD only: turn the sample clockwise by this many degrees, image and "
              "outlines alike, since the viewer cannot rotate it."),
    )
    _ = preprocess_command.add_argument(
        "--annotations",
        default=None,
        type=existing_file,
        help=("For Visium and Visium HD: CSV of spot or cell annotations, with a 'barcode' or "
              "'cell_id' column. Column pairs '<name>_1' and '<name>_2' become embeddings, every "
              "other column a cell set list. Only the spots or cells it lists are kept. Without "
              "it, a Space Ranger directory gives Space Ranger's own UMAP and clusters."),
    )
    _ = preprocess_command.add_argument(
        "--sample",
        default=None,
        type=str,
        help=("For Visium and Visium HD: sample name, and rows of the annotations CSV to use, "
              "by its 'sample' column. Required for a Space Ranger directory, and with an "
              "annotations CSV for Visium HD; defaults to the library id of an .h5ad."),
    )
    _ = preprocess_command.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace the output if it already exists.",
    )
    _ = preprocess_command.add_argument(
        "--single-threaded",
        action="store_true",
        help="For Xenium only: load and write images using single-threaded dask scheduler. In case of memory overload."
    )


    build_command = commands.add_parser(
        "build",
        help=(
            "Build a Vitessce config view from a YAML template. The JSON config view will be saved "
            "to the same directory as the template, with the reference 'template' replaced by 'view' if necessary."
        ),
    )
    _ = build_command.add_argument(
        "--template",
        type=existing_file,
        required=True,
        help="Path to the Vitessce view YAML template.",
    )
    _ = build_command.add_argument(
        "--build-only",
        action="store_true",
        help="Whether to build only the view file and not serve it.",
    )
    _ = build_command.add_argument(
        "--port",
        type=int,
        default=8008,
        help="Port to serve the view on.",
    )


    serve_command = commands.add_parser(
        "serve",
        help="Serve a Vitessce config view from a JSON config file.",
    )
    _ = serve_command.add_argument(
        "--config",
        type=existing_file,
        required=True,
        help="Path to the Vitessce view JSON config.",
    )
    _ = serve_command.add_argument(
        "--port",
        type=int,
        default=8008,
        help="Port to serve the view on.",
    )

    return parser.parse_args()


def main():
    args = parse_args()

    if args.command == "preprocess":
        if args.type == "anndata":
            preprocess.prepare_anndata(
                source_path = Path(args.input),
                output_path = args.output,
                options = {
                    "subset": args.subset,
                    "overwrite": args.overwrite
                }
            )

        elif args.type == "visium":
            preprocess.prepare_visium(
                source_path = Path(args.input),
                output_path = args.output,
                options = {
                    "annotations_path": args.annotations,
                    "sample": args.sample,
                    "overwrite": args.overwrite
                }
            )

        elif args.type == "visium_hd":
            if args.image is None:
                raise SystemExit("--image is required for visium_hd")
            preprocess.prepare_visium_hd(
                source_path = Path(args.input),
                output_path = args.output,
                options = {
                    "image_path": Path(args.image),
                    "rotate": args.rotate,
                    "annotations_path": args.annotations,
                    "sample": args.sample,
                    "overwrite": args.overwrite
                }
            )

        else:
            preprocess.prepare_xenium(
                source_path = Path(args.input),
                output_path = args.output,
                options = {
                    "umap_path": args.umap,
                    "clusters_path": args.clusters,
                    "overwrite": args.overwrite,
                    "single_threaded": args.single_threaded
                }
            )
        return

    if args.command == "build":
        template_path = Path(args.template)
        config_path = build.build_config(template_path)
        if args.build_only:
            return
    else:
        config_path = Path(args.config)

    serve.serve_config(config_path, port=args.port)


if __name__ == "__main__":
    main()
